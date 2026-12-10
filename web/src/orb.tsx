// The living orb, ported from research/design/living-orb.tsx: shaders and state presets unchanged apart from the cheap variant.
import { useEffect, useRef, useState, type ReactNode } from "react";

export type OrbState = "idle" | "welcome" | "roleSelect" | "listening" | "thinking" | "speaking" | "morphToMic" | "active";
/** Audio amplitude 0..1, written by whoever has the sound and read by the render loop without re-rendering React. */
export type OrbLevel = { current: number };

interface UniformTargets {
  energy: number;
  turbulence: number;
  swirl: number;
  rippleFreq: number;
  rippleAmp: number;
  rippleDir: number; // -1.0 inward (listening), +1.0 outward (speaking)
  tealMix: number;
  split: number;
  lavenderMix: number;
  luminance: number;
  breathAmp: number;
  haloStrength: number;
  dampingSpeed: number;
}

const STATE_PRESETS: Record<OrbState, UniformTargets> = {
  idle: {
    energy: 0.22,
    turbulence: 0.25,
    swirl: 0.08,
    rippleFreq: 8.0,
    rippleAmp: 0.0,
    rippleDir: 1.0,
    tealMix: 0.14,
    split: 0.0,
    lavenderMix: 0.0,
    luminance: 1.02,
    breathAmp: 0.03, // ±3% at 0.25 Hz
    haloStrength: 0.45,
    dampingSpeed: 3.2,
  },
  welcome: {
    energy: 0.46,
    turbulence: 0.42,
    swirl: 0.18,
    rippleFreq: 7.5,
    rippleAmp: 0.16,
    rippleDir: 1.0,
    tealMix: 0.1,
    split: 0.0,
    lavenderMix: 0.04,
    luminance: 1.24,
    breathAmp: 0.025,
    haloStrength: 0.72,
    dampingSpeed: 3.8,
  },
  roleSelect: {
    energy: 0.42,
    turbulence: 0.36,
    swirl: 0.15,
    rippleFreq: 9.0,
    rippleAmp: 0.04,
    rippleDir: 1.0,
    tealMix: 0.5,
    split: 1.0, // Triggers 2-sphere smin metaball bifurcation
    lavenderMix: 0.03,
    luminance: 1.12,
    breathAmp: 0.015,
    haloStrength: 0.58,
    dampingSpeed: 4.0,
  },
  listening: {
    energy: 0.62,
    turbulence: 0.58,
    swirl: 0.22,
    rippleFreq: 16.0,
    rippleAmp: 0.58,
    rippleDir: -1.0, // Pulling gently inward (-uTime radial phase)
    tealMix: 0.68,
    split: 0.0,
    lavenderMix: 0.06,
    luminance: 1.14,
    breathAmp: 0.01,
    haloStrength: 0.62,
    dampingSpeed: 5.5,
  },
  thinking: {
    energy: 0.68,
    turbulence: 0.65,
    swirl: 1.45, // Smooth rotational vortex
    rippleFreq: 11.0,
    rippleAmp: 0.12,
    rippleDir: -1.0,
    tealMix: 0.46,
    split: 0.0,
    lavenderMix: 0.62, // Subtle lavender-gold-teal shimmer
    luminance: 1.16,
    breathAmp: 0.015,
    haloStrength: 0.65,
    dampingSpeed: 3.6,
  },
  speaking: {
    energy: 0.78,
    turbulence: 0.62,
    swirl: 0.25,
    rippleFreq: 14.5,
    rippleAmp: 0.72,
    rippleDir: 1.0, // Radiating outward (+uTime radial phase)
    tealMix: 0.16,
    split: 0.0,
    lavenderMix: 0.02,
    luminance: 1.22,
    breathAmp: 0.01,
    haloStrength: 0.74,
    dampingSpeed: 6.2,
  },
  morphToMic: {
    energy: 0.36,
    turbulence: 0.28,
    swirl: 0.12,
    rippleFreq: 10.0,
    rippleAmp: 0.08,
    rippleDir: -1.0,
    tealMix: 0.06, // warmer than the prototype: the docked mic reads as saffron
    split: 0.0,
    lavenderMix: 0.0,
    luminance: 0.98,
    breathAmp: 0.018,
    haloStrength: 0.48,
    dampingSpeed: 5.2,
  },
  active: {
    energy: 0.48,
    turbulence: 0.42,
    swirl: 0.28,
    rippleFreq: 10.0,
    rippleAmp: 0.14,
    rippleDir: 1.0,
    tealMix: 0.48, // Balanced saffron & teal flow
    split: 0.0,
    lavenderMix: 0.05,
    luminance: 1.12,
    breathAmp: 0.02,
    haloStrength: 0.56,
    dampingSpeed: 4.0,
  },
};

const VERTEX_SHADER_SOURCE = `
  attribute vec2 aPosition;
  varying vec2 vUv;
  void main() {
    vUv = aPosition * 0.5 + 0.5;
    gl_Position = vec4(aPosition, 0.0, 1.0);
  }
`;

const FRAGMENT_SHADER_SOURCE = `
  precision highp float;

  varying vec2 vUv;

  uniform vec2 uResolution;
  uniform float uTime;
  uniform float uEnergy;
  uniform float uTurbulence;
  uniform float uSwirl;
  uniform float uRippleFreq;
  uniform float uRippleAmp;
  uniform float uRippleDir;
  uniform float uTealMix;
  uniform float uSplit;
  uniform float uSquash;
  uniform float uLavenderMix;
  uniform float uLuminance;
  uniform float uAudioLevel;
  uniform float uBreathScale;
  uniform float uHaloStrength;

  // --- 3D Simplex Noise (Ashima Arts / Stefan Gustavson) ---
  vec4 permute(vec4 x) {
    return mod(((x * 34.0) + 1.0) * x, 289.0);
  }
  vec4 taylorInvSqrt(vec4 r) {
    return 1.79284291400159 - 0.85373472095314 * r;
  }

  float snoise(vec3 v) {
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);

    vec3 i  = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);

    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);

    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy;
    vec3 x3 = x0 - D.yyy;

    i = mod(i, 289.0);
    vec4 p = permute(permute(permute(
              i.z + vec4(0.0, i1.z, i2.z, 1.0))
            + i.y + vec4(0.0, i1.y, i2.y, 1.0))
            + i.x + vec4(0.0, i1.x, i2.x, 1.0));

    float n_ = 1.0 / 7.0;
    vec3 ns = n_ * D.wyz - D.xzx;

    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);

    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);

    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);

    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);

    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));

    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;

    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);

    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x;
    p1 *= norm.y;
    p2 *= norm.z;
    p3 *= norm.w;

    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
  }

  // --- 2-Pass Domain-Warped FBM ---
  float fbm(vec3 p) {
    float v = 0.0;
    float a = 0.52;
    for (int i = 0; i < 3; i++) {
      v += a * snoise(p);
      p = p * 2.03 + vec3(17.1, 31.7, 11.3);
      a *= 0.5;
    }
    return v;
  }

  float warpedFbm(vec3 p, float t) {
  #ifdef CHEAP
    return fbm(p + vec3(0.0, t * 0.22, -t * 0.14));
  #else
    // Pass 1
    vec3 q = vec3(
      fbm(p + vec3(0.0, t * 0.22, -t * 0.14)),
      fbm(p + vec3(5.2, -t * 0.18, 1.3)),
      fbm(p + vec3(-2.8, 3.7, t * 0.20))
    );
    // Pass 2
    vec3 r = vec3(
      fbm(p + 1.15 * q + vec3(1.7, 9.2, t * 0.15)),
      fbm(p + 1.15 * q + vec3(8.3, 2.8, -t * 0.17)),
      fbm(p + 1.15 * q + vec3(-4.1, 6.1, t * 0.12))
    );
    return fbm(p + 0.95 * r);
  #endif
  }

  // --- Polynomial Smooth Minimum (Metaball Blending) ---
  float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / max(k, 0.0001), 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
  }

  // --- 2D Rotation Matrix for Swirl ---
  mat2 rot2D(float a) {
    float c = cos(a);
    float s = sin(a);
    return mat2(c, -s, s, c);
  }

  // --- 3D Orb Signed Distance Function ---
  float mapOrb(vec3 p) {
    // Volume-preserving elastic squash & stretch for morphToMic
    float sy = 1.0 + uSquash;
    float sxz = inversesqrt(max(sy, 0.35));
    vec3 q = vec3(p.x / sxz, p.y / sy, p.z / sxz);

    // Subtle audio-reactive expansion + 0.25Hz breathing
    float audioExpand = 1.0 + uAudioLevel * 0.045 * (0.4 + 0.6 * uEnergy);
    float baseRadius = 0.80 * uBreathScale * audioExpand;

    // Slight radius reduction during bifurcation so both lobes fit comfortably
    float r = baseRadius * (1.0 - uSplit * 0.17);
    float sep = uSplit * 0.54;

    float d1 = length(q - vec3(-sep, 0.0, 0.0)) - r;
    float d2 = length(q - vec3(sep, 0.0, 0.0)) - r;

    // Smooth-minimum metaball pinch
    float k = mix(0.14, 0.44, uSplit);
    float d = smin(d1, d2, k);

    // Organic liquid-glass surface undulation
    float flowTime = uTime * (0.45 + 0.45 * uEnergy);
    float surfNoise = snoise(q * 2.15 + vec3(flowTime * 0.35, -flowTime * 0.28, flowTime * 0.22));
    float dispAmp = (0.012 + 0.022 * uTurbulence) * (1.0 + uAudioLevel * 0.55);
    d -= surfNoise * dispAmp;

    // Acoustic radial ripples on the surface
    if (uRippleAmp > 0.005) {
      float radialDist = length(q.xy);
      float ripplePhase = radialDist * uRippleFreq - uTime * 4.2 * uRippleDir;
      float ripple = sin(ripplePhase) * exp(-radialDist * 1.15);
      float activeAmp = uRippleAmp * (0.22 + 0.78 * uAudioLevel);
      d -= ripple * activeAmp * 0.022;
    }

    return d * min(sy, sxz);
  }

  // --- Analytical SDF Gradient Normal + Micro-Warp ---
  vec3 calcNormal(vec3 p) {
    const float eps = 0.0025;
    vec2 e = vec2(eps, -eps);
    vec3 n = normalize(
      e.xyy * mapOrb(p + e.xyy) +
      e.yyx * mapOrb(p + e.yyx) +
      e.yxy * mapOrb(p + e.yxy) +
      e.xxx * mapOrb(p + e.xxx)
    );
    return n;
  }

  // --- Light-Mode Tuned Color Palette ---
  vec3 sampleInternalPalette(float f1, float f2, vec3 pos, float tealWeight) {
    vec3 saffronDeep  = vec3(0.961, 0.620, 0.043); // #F59E0B
    vec3 warmAmber    = vec3(0.984, 0.573, 0.235); // #FB923C
    vec3 softGold     = vec3(0.992, 0.902, 0.541); // #FDE68A
    vec3 softPeach    = vec3(0.992, 0.643, 0.686); // #FDA4AF
    vec3 calmTeal     = vec3(0.078, 0.722, 0.651); // #14B8A6
    vec3 skyAqua      = vec3(0.220, 0.741, 0.973); // #38BDF8
    vec3 pearlWhite   = vec3(1.000, 0.992, 0.976); // #FFFDF9
    vec3 softLavender = vec3(0.769, 0.710, 0.992); // #C4B5FD

    // Warm golden-coral base current
    vec3 warmCol = mix(saffronDeep, warmAmber, smoothstep(-0.4, 0.35, f1));
    warmCol = mix(warmCol, softPeach, smoothstep(0.05, 0.65, f2) * 0.55);
    warmCol = mix(warmCol, softGold, smoothstep(0.25, 0.85, f1 * 0.6 + f2 * 0.4) * 0.75);

    // Calming teal-aqua current
    vec3 coolCol = mix(calmTeal, skyAqua, smoothstep(-0.35, 0.5, f2));
    coolCol = mix(coolCol, pearlWhite, smoothstep(0.35, 0.9, f1) * 0.45);

    // RoleSelect spatial bifurcation: left lobe warm saffron, right lobe calming teal
    float splitBias = smoothstep(-0.48, 0.48, pos.x);
    float effectiveTeal = mix(tealWeight, splitBias, uSplit);

    // Smooth pearlescent bridge right at x ~ 0 during bifurcation
    float bridge = exp(-pos.x * pos.x * 16.0) * uSplit;

    vec3 col = mix(warmCol, coolCol, clamp(effectiveTeal, 0.0, 1.0));

    // Subtle lavender shimmer for thinking state
    float lavRibbon = smoothstep(0.1, 0.75, f2 - f1 * 0.35) * uLavenderMix;
    col = mix(col, softLavender, lavRibbon * 0.55);

    // Pearlescent luminous ribbons
    float pearlRibbon = smoothstep(0.42, 0.88, f1 * 0.55 + f2 * 0.45);
    col = mix(col, pearlWhite, pearlRibbon * 0.48 + bridge * 0.32);

    return col;
  }

  void main() {
    // Aspect-corrected normalized coordinates centered at (0, 0)
    vec2 uv = (gl_FragCoord.xy - 0.5 * uResolution.xy) / min(uResolution.x, uResolution.y);
    uv *= 2.0;

    // Camera setup
    vec3 ro = vec3(0.0, 0.0, 3.15);
    vec3 rd = normalize(vec3(uv, -1.95));

    // --- 1. Soft Warm Ambient Contact Shadow beneath the Orb ---
    // Elliptical shadow positioned below the orb, widening with uSplit
    vec2 shadowCenter = vec2(0.0, -0.78);
    vec2 shadowScale = vec2(1.0 / (0.68 + uSplit * 0.42), 1.0 / 0.17);
    vec2 sp = (uv - shadowCenter) * shadowScale;
    float shadowDist = length(sp);
    float shadowFalloff = exp(-shadowDist * shadowDist * 1.95);
    // Warm taupe-amber shadow tint (zero muddy gray)
    vec3 shadowColor = vec3(0.76, 0.67, 0.59);
    float shadowAlpha = shadowFalloff * 0.15 * (0.85 + 0.15 * uBreathScale);

    // --- 2. Whisper-Soft Outer Pearlescent Halo ---
    // Matches the 2-lobe silhouette when split
    float haloSep = uSplit * 0.36;
    float dHalo1 = length(uv - vec2(-haloSep, 0.0));
    float dHalo2 = length(uv - vec2(haloSep, 0.0));
    float dHalo = smin(dHalo1, dHalo2, 0.25);
    float haloGlow = exp(-max(dHalo - 0.46, 0.0) * 3.4) * uHaloStrength * 0.28;
    vec3 haloWarm = vec3(0.995, 0.86, 0.64);
    vec3 haloCool = vec3(0.68, 0.93, 0.92);
    float haloSide = mix(uTealMix, smoothstep(-0.35, 0.35, uv.x), uSplit);
    vec3 haloColor = mix(haloWarm, haloCool, haloSide * 0.65);

    // Combine background atmosphere (shadow + soft halo) with alpha compositing
    vec3 bgCol = shadowColor * shadowAlpha + haloColor * haloGlow * (1.0 - shadowAlpha);
    float bgAlpha = clamp(shadowAlpha + haloGlow * (1.0 - shadowAlpha), 0.0, 1.0);
    if (bgAlpha > 0.001) {
      bgCol /= bgAlpha;
    }

    // --- 3. Raymarch the 3D Liquid-Pearl Orb ---
    float t = 0.0;
    float tMax = 5.5;
    float hit = 0.0;
    float minDist = 10.0;

    for (int i = 0; i < MARCH_STEPS; i++) {
      vec3 p = ro + rd * t;
      float d = mapOrb(p);
      minDist = min(minDist, d);
      if (d < 0.0018) {
        hit = 1.0;
        break;
      }
      t += d * 0.88;
      if (t > tMax) break;
    }

    // Soft anti-aliased silhouette edge
    float edgeSoftness = 0.012;
    float orbMask = hit > 0.5 ? 1.0 : smoothstep(edgeSoftness, 0.0, minDist);

    if (orbMask <= 0.001) {
      gl_FragColor = vec4(bgCol, bgAlpha);
      return;
    }

    vec3 p = ro + rd * t;
    vec3 N = calcNormal(p);
    vec3 V = -rd;

    // Subtle liquid-glass normal perturbation using 3D Simplex Noise
    float nTime = uTime * (0.4 + 0.35 * uEnergy);
    vec3 microN = vec3(
      snoise(p * 3.4 + vec3(nTime * 0.3, 1.2, 0.0)),
      snoise(p * 3.4 + vec3(0.0, nTime * 0.3, 4.7)),
      snoise(p * 3.4 + vec3(2.9, 0.0, nTime * 0.3))
    );
    N = normalize(N + microN * (0.045 + 0.055 * uTurbulence));

    // --- 4. Internal Volumetric Currents along Refracted View Ray ---
    vec3 R = refract(rd, N, 0.72);
    vec3 volAccum = vec3(0.0);
    float weightSum = 0.0;
    float flowSpeed = uTime * (0.35 + 0.55 * uEnergy);

    for (int i = 0; i < LAYERS; i++) {
      float fi = float(i);
      float depth = 0.16 + fi * (0.88 / float(LAYERS));
      vec3 sp3 = p + R * depth;

      // Apply smooth rotational vortex in thinking state
      if (uSwirl > 0.01) {
        float rDist = length(sp3.xy);
        float angle = uSwirl * (1.35 - rDist * 0.65) * 1.4 + uTime * uSwirl * 0.55;
        sp3.xy = rot2D(angle) * sp3.xy;
        sp3.xz = rot2D(angle * 0.35) * sp3.xz;
      }

      // Acoustic ripple modulation inside the volume
      float rippleMod = 0.0;
      if (uRippleAmp > 0.01) {
        float rLen = length(sp3.xy);
        rippleMod = sin(rLen * uRippleFreq - uTime * 4.2 * uRippleDir)
                  * uRippleAmp * (0.2 + 0.8 * uAudioLevel) * 0.28;
      }

      vec3 noiseCoord = sp3 * (1.55 + 0.35 * uTurbulence) + vec3(0.0, -flowSpeed * 0.25, flowSpeed * 0.18);
      float f1 = warpedFbm(noiseCoord, flowSpeed) + rippleMod;
      float f2 = snoise(noiseCoord * 1.85 + vec3(f1 * 1.1, -flowSpeed * 0.2, 2.4));

      vec3 layerCol = sampleInternalPalette(f1, f2, sp3, uTealMix);
      // Deeper layers feel slightly warmer & more luminous (subsurface glow)
      float layerWeight = 1.0 - fi * 0.18;
      volAccum += layerCol * layerWeight;
      weightSum += layerWeight;
    }

    vec3 innerColor = volAccum / weightSum;

    // --- 5. Physical Light-Mode Shading: Fresnel, SSS, Specular & Bounce ---
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.8);

    // Soft top-left key light
    vec3 Lkey = normalize(vec3(-0.62, 0.72, 0.85));
    vec3 Hkey = normalize(Lkey + V);
    float keyDiff = max(dot(N, Lkey), 0.0);
    float specSharp = pow(max(dot(N, Hkey), 0.0), 36.0);
    float specSilky = pow(max(dot(N, Hkey), 0.0), 8.0);

    // Soft bottom-right warm bounce light for 3D volume
    vec3 Lbounce = normalize(vec3(0.55, -0.75, 0.45));
    float bounceDiff = max(dot(N, Lbounce), 0.0);

    // Core inner translucency & subsurface scattering
    float coreGlow = pow(NdotV, 1.35);
    vec3 pearlHighlight = vec3(1.000, 0.992, 0.976); // #FFFDF9

    vec3 orbColor = innerColor * (0.86 + 0.24 * keyDiff + 0.14 * coreGlow);
    // Warm subsurface bounce
    orbColor += vec3(0.99, 0.84, 0.72) * bounceDiff * 0.16;

    // Iridescent pearlescent Fresnel rim (peach/aqua tint shifting into #FFFDF9)
    vec3 iridTint = mix(
      vec3(1.00, 0.88, 0.84),
      vec3(0.84, 0.98, 0.97),
      0.5 + 0.5 * sin(N.x * 3.0 + N.y * 2.5 + uTime * 0.8)
    );
    vec3 rimColor = mix(iridTint, pearlHighlight, 0.55);
    orbColor = mix(orbColor, rimColor, fresnel * 0.72);

    // Glass specular sheen & silky clearcoat
    orbColor += pearlHighlight * specSharp * 0.62;
    orbColor += pearlHighlight * specSilky * 0.18;

    // Apply state luminance & subtle audio-reactive radiance
    orbColor *= uLuminance * (1.0 + uAudioLevel * 0.10);

    // Gentle highlight compression (keeps whites creamy and luminous, never harsh)
    orbColor = clamp(orbColor, 0.0, 1.0);

    // Translucent liquid-pearl alpha: rich body, softly translucent luminous rim
    float orbAlpha = mix(0.94, 0.985, coreGlow) * orbMask;

    // Alpha-composite the orb cleanly over the shadow & halo
    float outAlpha = orbAlpha + bgAlpha * (1.0 - orbAlpha);
    vec3 outColor = (orbColor * orbAlpha + bgCol * bgAlpha * (1.0 - orbAlpha)) / max(outAlpha, 0.0001);

    gl_FragColor = vec4(outColor, outAlpha);
  }
`;

const MAX_DPR = 1.25;
const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function compile(gl: WebGLRenderingContext, type: number, source: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  return gl.getShaderParameter(shader, gl.COMPILE_STATUS) ? shader : null;
}

/** Starts the render loop; returns its stop function, or null where WebGL cannot run the shader. */
function startOrb(canvas: HTMLCanvasElement, cheap: boolean, stateRef: { current: OrbState }, levelRef: OrbLevel | undefined,
  spring: { value: number; velocity: number }, onSlow: () => void) {
  // Software-rendered WebGL would burn the CPU the microphone needs: take the CSS orb instead.
  const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: false, antialias: false, failIfMajorPerformanceCaveat: true });
  if (!gl) return null;
  const defines = cheap ? "#define CHEAP\n#define MARCH_STEPS 32\n#define LAYERS 2\n" : "#define MARCH_STEPS 64\n#define LAYERS 4\n";
  const vs = compile(gl, gl.VERTEX_SHADER, VERTEX_SHADER_SOURCE);
  const fs = compile(gl, gl.FRAGMENT_SHADER, defines + FRAGMENT_SHADER_SOURCE);
  const program = gl.createProgram();
  if (!vs || !fs || !program) return null;
  gl.attachShader(program, vs);
  gl.attachShader(program, fs);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, "aPosition");
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

  const names = ["uResolution", "uTime", "uEnergy", "uTurbulence", "uSwirl", "uRippleFreq", "uRippleAmp", "uRippleDir",
    "uTealMix", "uSplit", "uSquash", "uLavenderMix", "uLuminance", "uAudioLevel", "uBreathScale", "uHaloStrength"] as const;
  const u = Object.fromEntries(names.map((name) => [name, gl.getUniformLocation(program, name)])) as
    Record<(typeof names)[number], WebGLUniformLocation | null>;

  const current: UniformTargets = { ...STATE_PRESETS[stateRef.current] };
  let level = 0;
  let frame = 0;
  let last = performance.now();
  let time = 0;
  let skip = false;
  let onScreen = true;
  let slow = 0; // a weak GPU cannot hold the full shader: count slow frames and step down once

  const render = (now: number) => {
    frame = requestAnimationFrame(render);
    // The docked mic runs at half rate: it is small and always on screen.
    if (cheap && (skip = !skip)) return;
    const gap = now - last;
    if (!cheap && gap < 250) {
      slow = gap > 30 ? slow + 1 : Math.max(0, slow - 1);
      if (slow > 45) { slow = -Infinity; onSlow(); }
    }
    const dt = Math.min(0.05, Math.max(0.001, gap * 0.001));
    last = now;
    time += dt;
    const target = STATE_PRESETS[stateRef.current];
    const alpha = 1 - Math.exp(-target.dampingSpeed * dt);
    for (const key of Object.keys(current) as (keyof UniformTargets)[]) current[key] += (target[key] - current[key]) * alpha;
    level += (Math.min(1, Math.max(0, levelRef?.current ?? 0)) - level) * (1 - Math.exp(-14 * dt));
    spring.velocity += (-135 * spring.value - 11.5 * spring.velocity) * dt;
    spring.value += spring.velocity * dt;

    gl.uniform2f(u.uResolution, canvas.width, canvas.height);
    gl.uniform1f(u.uTime, time);
    gl.uniform1f(u.uEnergy, current.energy);
    gl.uniform1f(u.uTurbulence, current.turbulence);
    gl.uniform1f(u.uSwirl, current.swirl);
    gl.uniform1f(u.uRippleFreq, current.rippleFreq);
    gl.uniform1f(u.uRippleAmp, current.rippleAmp);
    gl.uniform1f(u.uRippleDir, current.rippleDir);
    gl.uniform1f(u.uTealMix, current.tealMix);
    gl.uniform1f(u.uSplit, current.split);
    gl.uniform1f(u.uSquash, Math.max(-0.28, Math.min(0.32, spring.value)));
    gl.uniform1f(u.uLavenderMix, current.lavenderMix);
    gl.uniform1f(u.uLuminance, current.luminance);
    gl.uniform1f(u.uAudioLevel, level);
    gl.uniform1f(u.uBreathScale, 1 + Math.sin(time * 0.5 * Math.PI) * current.breathAmp);
    gl.uniform1f(u.uHaloStrength, current.haloStrength);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };

  const run = () => {
    cancelAnimationFrame(frame);
    if (onScreen && !document.hidden) {
      last = performance.now();
      frame = requestAnimationFrame(render);
    }
  };
  // offsetWidth ignores CSS transforms, so the fly-to-mic animation does not resize the backing store.
  const resize = new ResizeObserver(() => {
    const scale = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    canvas.width = Math.max(1, Math.round(canvas.offsetWidth * scale));
    canvas.height = Math.max(1, Math.round(canvas.offsetHeight * scale));
    gl.viewport(0, 0, canvas.width, canvas.height);
  });
  resize.observe(canvas);
  const visible = new IntersectionObserver(([entry]) => { onScreen = entry.isIntersecting; run(); });
  visible.observe(canvas);
  document.addEventListener("visibilitychange", run);
  run();

  return () => {
    cancelAnimationFrame(frame);
    resize.disconnect();
    visible.disconnect();
    document.removeEventListener("visibilitychange", run);
    // Phones allow only a handful of WebGL contexts; the orb mounts and unmounts often.
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  };
}

export function LivingOrb({ state, size, level, cheap = false, children }: {
  state: OrbState; size: number; level?: OrbLevel; cheap?: boolean; children?: ReactNode;
}) {
  const holder = useRef<HTMLSpanElement>(null);
  const stateRef = useRef(state);
  const spring = useRef({ value: 0, velocity: 0 });
  const [flat, setFlat] = useState(reducedMotion);
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    if (stateRef.current !== state) {
      if (state === "morphToMic") spring.current.velocity += 5.4;
      else if (stateRef.current === "morphToMic") spring.current.velocity -= 4.2;
      stateRef.current = state;
    }
  }, [state]);

  useEffect(() => {
    if (flat || !holder.current) return;
    // A fresh canvas per effect run: a lost context cannot be revived on the same one.
    const canvas = document.createElement("canvas");
    holder.current.prepend(canvas);
    const stop = startOrb(canvas, cheap || slow, stateRef, level, spring.current, () => setSlow(true));
    if (!stop) setFlat(true);
    return () => { stop?.(); canvas.remove(); };
  }, [cheap, slow, flat, level]);

  return <span ref={holder} className={`orb orb--${state}${flat ? " orb--flat" : ""}`} style={{ width: size, height: size }} aria-hidden="true">
    {children && <span className="orb-icon">{children}</span>}
  </span>;
}
