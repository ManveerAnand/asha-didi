"""Visits recorded on the phone without network, sent when it reconnects.

The phone sends the fields the ASHA confirmed, what it heard (if the browser could transcribe offline) and the
recording. With a Sarvam key the server re-transcribes the recording and keeps that transcript on the visit.
Confirmed fields are kept as she confirmed them; an unconfirmed visit is read from the transcript instead.
"""
import json
import os
from base64 import b64decode
from binascii import Error as Base64Error
from datetime import datetime

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import connect
from app.nlu.extract import extract
from app.routes import DraftFieldsInput, confirm_visit, households_from, prepare_draft
from app.voice import sarvam
from app.voice.routes import MAX_AUDIO_BYTES

router = APIRouter(prefix="/api")
CATEGORY_VISIT = {"pregnant": "ANC", "newborn": "HBNC", "child": "OTHER", "eligible_couple": "FP_REFERRAL"}


class OfflineVisit(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    recorded_at: datetime
    fields: DraftFieldsInput
    confirmed: bool = True
    transcript: str = Field(default="", max_length=3000)
    audio: str | None = Field(default=None, max_length=MAX_AUDIO_BYTES * 4 // 3 + 4)
    audio_type: str = Field(default="audio/webm", max_length=80)


def saved(db, client_id):
    row = db.execute("SELECT sync_result FROM visits WHERE client_id = ?", (client_id,)).fetchone()
    return json.loads(row["sync_result"]) if row and row["sync_result"] else None


async def server_transcript(payload):
    if not payload.audio or not sarvam.configured_keys():
        return None
    try:
        audio = b64decode(payload.audio, validate=True)
    except (Base64Error, ValueError):
        raise HTTPException(422, "invalid audio") from None
    if not audio:
        return None
    kind = payload.audio_type.split(";")[0].strip()
    extension = "mp4" if "mp4" in kind else "ogg" if "ogg" in kind else "webm"
    while (key := sarvam.active_key()) is not None:
        try:
            return await sarvam.transcribe(key, audio, f"offline.{extension}", kind) or None
        except sarvam.SarvamQuotaError:
            continue
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            return None  # Keep what the phone heard; the visit itself is already confirmed.
    return None


@router.post("/visits/offline")
async def sync_offline(payload: OfflineVisit):
    with connect() as db:
        if (result := saved(db, payload.client_id)) is not None:
            return result
    transcript = await server_transcript(payload) or payload.transcript.strip()
    fields = payload.fields.model_dump()
    recorded_at = payload.recorded_at
    local_time = recorded_at.astimezone().replace(tzinfo=None) if recorded_at.tzinfo else recorded_at
    with connect(write=True) as db:
        if (result := saved(db, payload.client_id)) is not None:
            return result
        households = households_from(db)
        if not payload.confirmed:
            chosen = fields["beneficiary_id"]
            if transcript:
                fields = extract(transcript, households)["fields"]
            # The household she picked on the phone wins over a name heard in the recording.
            if chosen is not None:
                fields["beneficiary_id"] = chosen
                household = next((h for h in households if h["id"] == chosen), None)
                if household and fields["visit_type"] is None:
                    fields["visit_type"] = CATEGORY_VISIT.get(household["category"])
        fields = prepare_draft(fields, households)["fields"]
        result = confirm_visit(db, fields, local_time, transcript, client_id=payload.client_id)
        db.execute("UPDATE visits SET sync_result = ? WHERE id = ?",
                   (json.dumps(result, ensure_ascii=False), result["visit"]["id"]))
        return result
