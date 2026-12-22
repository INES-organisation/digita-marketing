"""File d'attente des envois vers INES (table ines_outbox).

Une fiche client qui n'a pas pu partir vers INES après les essais immédiats n'est plus perdue : elle est rangée ici
puis rejoué par la tâche planifiée « outbox » (POST /internal/cron/outbox, cron d'INES toutes les 5 minutes).
Délai entre essais : 5 min, 10, 20… jusqu'à 6 h ; abandon après MAX_ATTEMPTS (journal d'erreur).
Chaque ligne est réservée par une seule requête (UPDATE … SKIP LOCKED) : deux workers ne rejouent jamais
la même ligne.
"""
import json
import logging

from .. import db

log = logging.getLogger("digita.outbox")
MAX_ATTEMPTS = 20
BATCH = 50


def enqueue(kind, payload):
    try:
        db.execute("INSERT INTO ines_outbox (kind, payload, next_at) VALUES (?, ?, LOCALTIMESTAMP + INTERVAL '5 minutes')",
                   [kind, json.dumps(payload, default=str)])
        log.warning("Envoi INES mis en file d'attente (%s) : %s", kind, payload.get("email") or payload.get("name") or "")
        return True
    except Exception as e:  # noqa: BLE001 — base indisponible : dernier recours, le journal
        log.error("Envoi INES PERDU (%s), file d'attente indisponible (%s) : %s", kind, e, payload)
        return False


def _claim():
    return db.fetch(
        "UPDATE ines_outbox SET attempts = attempts + 1, "
        "next_at = LOCALTIMESTAMP + (INTERVAL '5 minutes' * POWER(2, LEAST(attempts, 6))) "
        "WHERE id = (SELECT id FROM ines_outbox WHERE done_at IS NULL AND next_at <= LOCALTIMESTAMP "
        f"AND attempts < {MAX_ATTEMPTS} ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *")


def flush(senders):
    """Rejoue les envois dus. `senders` : {kind: fonction(payload) → bool}. Renvoie un résumé."""
    sent = failed = 0
    for _ in range(BATCH):
        row = _claim()
        if not row:
            break
        payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"])
        sender = senders.get(row["kind"])
        try:
            ok = bool(sender and sender(payload))
            error = None if ok else "envoi refusé ou INES indisponible"
        except Exception as e:  # noqa: BLE001
            ok, error = False, str(e)[:500]
        if ok:
            db.execute("UPDATE ines_outbox SET done_at = LOCALTIMESTAMP, last_error = NULL WHERE id = ?", [row["id"]])
            sent += 1
        else:
            db.execute("UPDATE ines_outbox SET last_error = ? WHERE id = ?", [error, row["id"]])
            failed += 1
            if row["attempts"] >= MAX_ATTEMPTS:
                log.error("Envoi INES abandonné après %d essais (%s #%d) : %s", MAX_ATTEMPTS, row["kind"], row["id"], payload)
    db.execute("DELETE FROM ines_outbox WHERE done_at < LOCALTIMESTAMP - INTERVAL '30 days'")
    return {"sent": sent, "failed": failed}


def pending_count():
    return db.fetch("SELECT COUNT(*) AS n FROM ines_outbox WHERE done_at IS NULL")["n"]
