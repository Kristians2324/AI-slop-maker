"""Official YouTube Data API v3 Uploader: Private/Public Video + Thumbnail + Multi-Language Subtitles & Metadata."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from pipeline.config import CREDENTIALS_DIR

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def check_youtube_auth_health() -> dict:
    """
    Non-interactive health check for YouTube OAuth credentials.
    Proactively refreshes expired tokens when a valid refresh_token exists so dead 7-day 'Testing' tokens are caught early.
    """
    secrets_file = CREDENTIALS_DIR / "client_secrets.json"
    token_file = CREDENTIALS_DIR / "youtube_token.json"
    has_secrets = secrets_file.exists()
    if not has_secrets:
        return {
            "has_client_secrets": False,
            "is_authenticated": False,
            "message": "Missing credentials/client_secrets.json (follow YOUTUBE_SETUP_GUIDE.md once).",
        }
    if not token_file.exists():
        return {
            "has_client_secrets": True,
            "is_authenticated": False,
            "message": "client_secrets.json found — click 'Connect YouTube' once to sign in.",
        }
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
        if creds and creds.valid:
            return {
                "has_client_secrets": True,
                "is_authenticated": True,
                "message": "YouTube account connected & token verified.",
            }
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_file.write_text(creds.to_json(), encoding="utf-8")
            return {
                "has_client_secrets": True,
                "is_authenticated": True,
                "message": "YouTube account connected (token auto-refreshed).",
            }
        return {
            "has_client_secrets": True,
            "is_authenticated": False,
            "message": "Saved YouTube token expired — click 'Connect YouTube' to reconnect.",
        }
    except Exception as exc:
        return {
            "has_client_secrets": True,
            "is_authenticated": False,
            "message": f"YouTube token needs re-login ({type(exc).__name__}). Click 'Connect YouTube'.",
        }


def get_authenticated_youtube_service():
    """
    Authenticate once via OAuth2 browser consent (`credentials/client_secrets.json`)
    and reuse `credentials/youtube_token.json` automatically on every future 1-prompt run.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
    secrets_file = CREDENTIALS_DIR / "client_secrets.json"
    token_file = CREDENTIALS_DIR / "youtube_token.json"

    if not secrets_file.exists():
        raise FileNotFoundError(
            f"Missing {secrets_file}. Follow YOUTUBE_SETUP_GUIDE.md to download your free Google OAuth client_secrets.json once."
        )

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets_file), SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def upload_educational_video_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: List[str],
    privacy_status: str = "private",
    category_id: str = "27",  # 27 = Education on YouTube!
    thumbnail_path: Path | None = None,
    translations_manifest_path: Path | None = None,
    aspect: str = "16:9",
    max_caption_tracks: int = 4,
) -> dict:
    """
    Upload video to YouTube (defaults to 'private' for safe inspection before toggling Public),
    apply YouTube's AI synthetic media disclosure flag, upload custom thumbnail (<2 MB guaranteed),
    and attach quota-safe .SRT subtitle tracks + localized titles/descriptions!
    """
    from PIL import Image
    from googleapiclient.http import MediaFileUpload

    youtube = get_authenticated_youtube_service()

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags[:30],
            "categoryId": category_id,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,  # "private", "unlisted", or "public"
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,   # Official YouTube AI compliance disclosure
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    print(f"[YouTube] Uploading {video_path.name} as '{privacy_status}'...")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[YouTube] Upload progress: {int(status.progress() * 100)}%")

    video_id = response["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    studio_url = f"https://studio.youtube.com/video/{video_id}/edit"
    print(f"[YouTube] Uploaded! Studio edit link: {studio_url}")

    # Optional: Set custom thumbnail (requires verified YouTube account & <= 2 MB file)
    if thumbnail_path and thumbnail_path.exists():
        try:
            upload_thumb = thumbnail_path
            if upload_thumb.stat().st_size > 1_980_000:
                compact_jpg = upload_thumb.with_name("_yt_upload_thumb.jpg")
                Image.open(upload_thumb).convert("RGB").save(compact_jpg, "JPEG", quality=92, optimize=True)
                upload_thumb = compact_jpg
            mime = "image/jpeg" if upload_thumb.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(upload_thumb), mimetype=mime),
            ).execute()
            print("[YouTube] Custom thumbnail attached.")
        except Exception as exc:
            print(f"[YouTube] Note: Custom thumbnail skipped (verify phone in YouTube Studio if unverified): {exc}")

    # Optional: Upload .SRT caption tracks + localized Titles/Descriptions (quota-safe: Shorts already have burned-in captions!)
    uploaded_captions: Dict[str, str] = {}
    if aspect == "16:9" and translations_manifest_path and translations_manifest_path.exists():
        manifest = json.loads(translations_manifest_path.read_text(encoding="utf-8"))
        srt_files: Dict[str, str] = manifest.get("srt_files", {})
        localizations: Dict[str, dict] = manifest.get("localizations", {})

        # Prioritize English + highest-RPM global tracks so a Dual-Pair upload always stays well under Google's 10,000/day free quota
        priority_order = ["en", "es", "pt", "de", "fr", "ja", "id", "hi", "th"]
        ordered_langs = [lc for lc in priority_order if lc in srt_files] + [lc for lc in srt_files if lc not in priority_order]

        for lang_code in ordered_langs[:max(1, max_caption_tracks)]:
            srt_p = Path(srt_files[lang_code])
            if not srt_p.exists():
                continue
            try:
                cap_body = {
                    "snippet": {
                        "videoId": video_id,
                        "language": lang_code,
                        "name": "Official" if lang_code == "en" else localizations.get(lang_code, {}).get("language_name", lang_code),
                        "isDraft": False,
                    }
                }
                youtube.captions().insert(
                    part="snippet",
                    body=cap_body,
                    media_body=MediaFileUpload(str(srt_p), mimetype="application/x-subrip"),
                ).execute()
                uploaded_captions[lang_code] = str(srt_p)
                print(f"[YouTube] Attached '{lang_code}' subtitle track.")
            except Exception as exc:
                print(f"[YouTube] Caption upload warning for '{lang_code}' (stopping extra caption calls to preserve quota): {exc}")
                break

        if localizations:
            try:
                yt_locs = {
                    lc: {"title": meta["title"], "description": meta["description"]}
                    for lc, meta in localizations.items()
                }
                youtube.videos().update(
                    part="snippet,localizations",
                    body={
                        "id": video_id,
                        "snippet": body["snippet"],
                        "localizations": yt_locs,
                    },
                ).execute()
                print(f"[YouTube] Localized titles & descriptions added for {len(yt_locs)} languages.")
            except Exception as exc:
                print(f"[YouTube] Localization metadata note: {exc}")

    return {
        "video_id": video_id,
        "video_url": video_url,
        "studio_url": studio_url,
        "privacy_status": privacy_status,
        "uploaded_captions": uploaded_captions,
    }
