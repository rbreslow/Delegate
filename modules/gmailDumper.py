#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Gmail dumper / enumerator helpers for Domain-Wide Delegation.
Keeps all original functions AND adds:
- listDelegates
- listSendAsSignatures
- getVacationResponder
- listFilters
- listForwardingAddresses
- searchMessages
- dumpMessageFull
"""

import json
import base64
from datetime import datetime
from pprint import pprint
from bs4 import BeautifulSoup
from google.oauth2 import service_account
from googleapiclient import discovery
from googleapiclient.errors import HttpError

# Default scopes (can be overridden per-call)
DEFAULT_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.settings.basic",
    "https://www.googleapis.com/auth/gmail.settings.sharing",
]

# --------------------------- Core helpers ---------------------------

def get_gmail_service(service_account_key, impersonate, scopes=None):
    """Builds a Gmail service for the impersonated user with the given scopes."""
    with open(service_account_key, "r") as f:
        service_creds = json.load(f)

    creds = service_account.Credentials.from_service_account_info(
        service_creds, scopes=scopes or DEFAULT_SCOPES
    )
    delegated = creds.with_subject(impersonate)
    try:
        return discovery.build("gmail", "v1", credentials=delegated, cache_discovery=False)
    except Exception as e:
        print(f"[!] Error creating Gmail service as {impersonate}: {e}")
        return None

def _headers_to_map(payload):
    return {h["name"]: h["value"] for h in payload.get("headers", [])}

def _decode_part_data(data):
    return base64.urlsafe_b64decode(data.encode("utf-8"))

# --------------------------- Original functions (kept) ---------------------------
import os
import re

def _iter_parts(part):
    """Yield all leaf parts in a (possibly nested) Gmail payload."""
    if not isinstance(part, dict):
        return
    parts = part.get("parts")
    if parts:
        for p in parts:
            yield from _iter_parts(p)
    else:
        yield part

def _decode_body(part):
    """Return (mimeType, decoded_bytes) for a single part, or (None, None)."""
    mime = part.get("mimeType", "")
    b = (part.get("body") or {}).get("data")
    if not b:
        return None, None
    try:
        return mime, base64.urlsafe_b64decode(b.encode("utf-8"))
    except Exception:
        return None, None

def readEmails(service_account_key, impersonate, save_html=True, outdir="html_dump"):
    """Read last 200 emails and print full HTML when available (default)."""
    gmail_service = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not gmail_service:
        print("[!] Could not build Gmail service.")
        return

    # Ensure output dir for saved HTML
    if save_html:
        os.makedirs(outdir, exist_ok=True)

    # Grab messages
    result = gmail_service.users().messages().list(
        maxResults=200, userId='me', includeSpamTrash=True, q=''
    ).execute()
    messages = result.get('messages', [])

    for msg in messages:
        msg_id = msg['id']
        print(f"\n======================= Message : {msg_id}  =======================")
        txt = gmail_service.users().messages().get(
            userId='me', id=msg_id, format="full"
        ).execute()

        payload = txt.get('payload', {})
        headers = {h['name']: h['value'] for h in payload.get('headers', [])}
        subject = headers.get('Subject', '(no subject)')
        sender  = headers.get('From', '(unknown sender)')

        print("Subject: ", subject)
        print("From: ", sender)

        # Collect bodies
        html_bodies = []
        text_bodies = []
        for p in _iter_parts(payload) or []:
            mime, data = _decode_body(p)
            if not mime or data is None:
                continue
            if mime.startswith("text/html"):
                html_bodies.append(data.decode("utf-8", errors="ignore"))
            elif mime.startswith("text/plain"):
                text_bodies.append(data.decode("utf-8", errors="ignore"))

        # Prefer HTML (print full). If multiple HTML parts, print all (separated)
        if html_bodies:
            for idx, html in enumerate(html_bodies, 1):
                print(f"\n--- HTML Part #{idx} (full) ---")
                print(html)
                if save_html:
                    fn = os.path.join(outdir, f"{msg_id}_part{idx}.html")
                    with open(fn, "w", encoding="utf-8") as f:
                        f.write(html)
                    print(f"[+] Saved HTML to {fn}")
        elif text_bodies:
            # Fallback: print the (joined) text parts
            print("\n--- TEXT (no HTML part found) ---")
            print("\n\n".join(text_bodies))
        else:
            print("\n[!] No printable text parts found in this message.")

def listEmails(service_account_key, impersonate):
    """List last 200 messages with Subject/From."""
    print("++++++++++++++++ Listing Gmail emails ++++++++++++++++")
    gmail = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not gmail:
        return

    result = gmail.users().messages().list(maxResults=200, userId='me').execute()
    messages = result.get('messages', []) or []
    for msg in messages:
        print("\n======================= Gmail Message id: " + str(msg['id']) + "  =======================")
        txt = gmail.users().messages().get(userId='me', id=msg['id'], format="metadata",
                                           metadataHeaders=["Subject", "From"]).execute()
        payload = txt.get('payload', {})
        headers = _headers_to_map(payload)
        subject = headers.get('Subject', '(no subject)')
        sender = headers.get('From', '(unknown)')
        print("Subject: ", subject)
        print("From: ", sender)

def listFolders(service_account_key, impersonate):
    """List labels (folders)."""
    gmail = get_gmail_service(service_account_key, impersonate)
    if not gmail:
        return
    results = gmail.users().labels().list(userId='me').execute()
    labels = results.get('labels', [])
    if not labels:
        print("No labels (folders) found in Gmail.")
    else:
        print("Labels (folders) in Gmail:")
        for label in labels:
            print(f"Label Name: {label['name']}")

def listEmailFromLabel(service_account_key, impersonate, labelName):
    """List messages within a label."""
    gmail = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not gmail:
        return

    label_resp = gmail.users().labels().list(userId='me').execute()
    label_id = None
    for l in label_resp.get('labels', []):
        if l['name'] == labelName:
            label_id = l['id']
            break

    if label_id is None:
        print(f"Label '{labelName}' not found.")
        return

    results = gmail.users().messages().list(userId='me', labelIds=[label_id], maxResults=200).execute()
    messages = results.get('messages', []) or []
    for msg in messages:
        print("\n======================= Gmail Message id: " + str(msg['id']) + "  =======================")
        txt = gmail.users().messages().get(userId='me', id=msg['id'], format="metadata",
                                           metadataHeaders=["Subject", "From"]).execute()
        payload = txt.get('payload', {})
        headers = _headers_to_map(payload)
        subject = headers.get('Subject', '(no subject)')
        sender = headers.get('From', '(unknown)')
        print("Subject: ", subject)
        print("From: ", sender)

def readFromLabel(service_account_key, impersonate, labelName):
    """Read and print snippets from a specific label."""
    gmail = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not gmail:
        return

    label_resp = gmail.users().labels().list(userId='me').execute()
    label_id = None
    for l in label_resp.get('labels', []):
        if l['name'] == labelName:
            label_id = l['id']
            break

    if label_id is None:
        print(f"Label '{labelName}' not found.")
        return

    results = gmail.users().messages().list(userId='me', labelIds=[label_id], maxResults=200).execute()
    messages = results.get('messages', []) or []
    if not messages:
        print(f"No emails found in label '{labelName}'.")
        return

    for message in messages:
        msg = gmail.users().messages().get(userId='me', id=message['id'], format="full").execute()
        payload = msg.get('payload', {})
        headers = _headers_to_map(payload)
        subject = headers.get('Subject', '(no subject)')
        sender = headers.get('From', '(unknown)')
        ts = int(msg.get('internalDate', "0")) / 1000 if msg.get('internalDate') else 0
        date_time = datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S') if ts else "?"
        print(f"Subject: {subject}")
        print(f"From: {sender}")
        print(f"Date: {date_time}")
        print("Message Body:")
        print(msg.get('snippet', ''))

def send_message(service, user_id, message):
    """Send a raw message via Gmail API."""
    try:
        return service.users().messages().send(userId=user_id, body=message).execute()
    except HttpError as error:
        raise error

def create_message(sender, to, subject, message_text):
    """Create a RFC822-like base64url-encoded raw email."""
    raw = f"From: {sender}\nTo: {to}\nSubject: {subject}\n\n{message_text}"
    return {'raw': base64.urlsafe_b64encode(raw.encode("utf-8")).decode("utf-8")}

def sendEmail(service_account_key, impersonate, recipient, subject, content):
    """Send an email as the impersonated user."""
    gmail = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.send"
    ])
    if not gmail:
        return
    try:
        msg = create_message('me', recipient, subject, content)
        send_message(gmail, 'me', msg)
        print(f"===> Email sent to {recipient} successfully.\n")
    except HttpError as e:
        print(f"Email sending failed: {e}")

def save_attachment(filename, file_data):
    with open(filename, 'wb') as f:
        f.write(file_data)
        print(f"===> Downloaded attachment : {filename}")

def downloadAttachments(service_account_key, impersonate):
    """Download attachments from last 200 emails."""
    gmail = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not gmail:
        return

    results = gmail.users().messages().list(userId='me', maxResults=200).execute()
    messages = results.get('messages', []) or []

    if not messages:
        print("No emails found in Gmail.")
        return

    for message in messages:
        msg = gmail.users().messages().get(userId='me', id=message['id'], format="full").execute()
        def walk(p):
            for part in (p.get('parts') or []):
                filename = part.get('filename') or ""
                body = part.get('body', {}) or {}
                attach_id = body.get('attachmentId')
                if attach_id and filename:
                    attachment = gmail.users().messages().attachments().get(
                        userId='me', messageId=msg['id'], id=attach_id
                    ).execute()
                    file_data = base64.urlsafe_b64decode(attachment['data'].encode('utf-8'))
                    print(f"+++ Found attachment : {filename}")
                    save_attachment(filename, file_data)
                # recurse
                if part.get('parts'):
                    walk(part)
        walk(msg.get('payload', {}))

# --------------------------- NEW: Flag-11 / Flag-14 helpers ---------------------------

def listDelegates(service_account_key, impersonate):
    """Lists mailbox delegates for the user (Flag-11 lead)."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.settings.sharing"
    ])
    if not svc:
        return
    try:
        resp = svc.users().settings().delegates().list(userId='me').execute()
        delegates = resp.get("delegates", [])
        print(f"Mailbox delegates for {impersonate}:")
        if not delegates:
            print("  (none)")
        for d in delegates:
            print(f"  - {d.get('delegateEmail')}")
    except HttpError as e:
        print(f"[!] listDelegates failed for {impersonate}: {e}")

def listSendAsSignatures(service_account_key, impersonate):
    """Lists sendAs entries and prints signatures (Flag-14 “Be polite”)."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.settings.basic"
    ])
    if not svc:
        return
    try:
        resp = svc.users().settings().sendAs().list(userId='me').execute()
        sendas = resp.get("sendAs", [])
        if not sendas:
            print(f"No sendAs entries for {impersonate}")
            return
        print(f"sendAs entries for {impersonate}:")
        for s in sendas:
            print(f"\n== {s.get('sendAsEmail')} ==")
            sig = s.get("signature") or ""
            if sig:
                print("Signature (raw HTML):")
                print(sig)
                try:
                    soup = BeautifulSoup(sig, "lxml")
                    print("\nSignature (text):")
                    print(soup.get_text("\n", strip=True))
                except Exception:
                    pass
            else:
                print("(no signature)")
    except HttpError as e:
        print(f"[!] listSendAsSignatures failed for {impersonate}: {e}")

def getVacationResponder(service_account_key, impersonate):
    """Shows Gmail vacation responder settings."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.settings.basic"
    ])
    if not svc:
        return
    try:
        vr = svc.users().settings().getVacation(userId='me').execute()
        print(f"Vacation responder for {impersonate}:")
        pprint(vr)
    except HttpError as e:
        print(f"[!] getVacationResponder failed: {e}")

def listFilters(service_account_key, impersonate):
    """Lists Gmail filters."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.settings.basic"
    ])
    if not svc:
        return
    try:
        resp = svc.users().settings().filters().list(userId='me').execute()
        flt = resp.get("filter", []) or resp.get("filters", [])
        if not flt:
            print(f"No filters for {impersonate}")
            return
        print(f"Filters for {impersonate}:")
        pprint(flt)
    except HttpError as e:
        print(f"[!] listFilters failed: {e}")

def listForwardingAddresses(service_account_key, impersonate):
    """Lists Gmail forwarding addresses."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.settings.basic"
    ])
    if not svc:
        return
    try:
        resp = svc.users().settings().forwardingAddresses().list(userId='me').execute()
        fwd = resp.get("forwardingAddresses", [])
        print(f"Forwarding addresses for {impersonate}:")
        if not fwd:
            print("  (none)")
        for addr in fwd:
            print(f"  - {addr.get('forwardingEmail')} (verified={addr.get('verificationStatus')})")
    except HttpError as e:
        print(f"[!] listForwardingAddresses failed: {e}")

def searchMessages(service_account_key, impersonate, query, max_results=100):
    """Runs a Gmail search (q=) and prints Subject/From/Snippet."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not svc:
        return
    try:
        user = 'me'
        next_token = None
        seen = 0
        print(f"Search '{query}' for {impersonate} (max {max_results})")
        while True:
            req = svc.users().messages().list(
                userId=user, q=query, maxResults=min(100, max_results - seen),
                pageToken=next_token
            )
            resp = req.execute()
            msgs = resp.get("messages", [])
            if not msgs:
                if seen == 0:
                    print("  (no results)")
                break
            for m in msgs:
                full = svc.users().messages().get(
                    userId=user, id=m["id"], format="metadata",
                    metadataHeaders=["Subject","From","Date"]
                ).execute()
                payload = full.get("payload", {})
                headers = _headers_to_map(payload)
                subject = headers.get("Subject","(no subject)")
                from_ = headers.get("From","(unknown)")
                snippet = full.get("snippet","")
                ts = int(full.get("internalDate","0"))/1000.0
                dt = datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "?"
                print(f"- {dt} | {subject} | {from_} | id={m['id']}")
                print(f"  snippet: {snippet}")
                seen += 1
                if seen >= max_results:
                    return
            next_token = resp.get("nextPageToken")
            if not next_token:
                break
    except HttpError as e:
        print(f"[!] searchMessages failed: {e}")

def dumpMessageFull(service_account_key, impersonate, message_id):
    """Fetches a message in 'full' format, prints headers and best-effort body."""
    svc = get_gmail_service(service_account_key, impersonate, scopes=[
        "https://www.googleapis.com/auth/gmail.readonly"
    ])
    if not svc:
        return
    try:
        full = svc.users().messages().get(userId='me', id=message_id, format="full").execute()
        payload = full.get("payload", {})
        headers = _headers_to_map(payload)
        print("Headers:")
        for k in ("From","To","Subject","Date","Delivered-To"):
            if headers.get(k):
                print(f"  {k}: {headers[k]}")

        # decode bodies
        bodies = []
        def walk(part):
            if not isinstance(part, dict):
                return
            mime = part.get("mimeType","")
            body = part.get("body",{}) or {}
            data = body.get("data")
            if data:
                raw = _decode_part_data(data)
                if "text/plain" in mime:
                    bodies.append(raw.decode("utf-8", errors="ignore"))
                elif "text/html" in mime:
                    try:
                        soup = BeautifulSoup(raw, "lxml")
                        bodies.append(soup.get_text("\n", strip=True))
                    except Exception:
                        bodies.append(raw.decode("utf-8", errors="ignore"))
            for p in part.get("parts",[]) or []:
                walk(p)

        if payload.get("parts"):
            for p in payload["parts"]:
                walk(p)
        else:
            walk(payload)

        print("\nBody preview:")
        print("\n---\n".join(bodies[:2]) or "(no body)")
    except HttpError as e:
        print(f"[!] dumpMessageFull failed: {e}")
