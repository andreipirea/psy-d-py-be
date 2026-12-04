"""Import the old Next.js CMS store (cms-store.json) into PostgreSQL.

WHY THIS SCRIPT EXISTS
The old CMS kept all site content in one JSON file inside the frontend
(psy-d-fe/data/cms-store.json), with every image embedded in it as base64
text. The new FastAPI routes read from Postgres tables instead. Creating the
tables and routes doesn't move the content: without this script the new CMS
starts empty and the site loses its header, contact text, services and images.

WHAT IT DOES
  1. Images: decodes every base64 image into a real file in uploads/images/
     and creates one `media` row per *unique* image (identical images that
     were uploaded several times are stored only once).
  2. Single types (header, hero, contact, ...): converts embedded image
     objects into media ids (e.g. header.logo -> logo_id), validates each one
     with the same Pydantic schema the API uses, and saves it to `site_settings`.
  3. Services and dividers: copied into their tables, list order -> `position`.
  Posts are skipped: the real posts already live in Postgres.

USAGE (from the psy-d-py-be folder)
  python import_cms_store.py ../psy-d-fe/data/cms-store.json
      Dry run: prints what would be imported. Writes nothing.
  python import_cms_store.py ../psy-d-fe/data/cms-store.json --commit
      Imports for real. Refuses if site_settings/services/dividers have rows.
  python import_cms_store.py ../psy-d-fe/data/cms-store.json --commit --replace
      Deletes existing site_settings/services/dividers rows first (test data).

Everything happens in ONE database transaction: if anything fails, no rows
are saved and the image files written so far are deleted again.
"""
import base64
import hashlib
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Dividers, Media, Services, SiteSettings
from app.schemas import SETTINGS_SCHEMAS, DividerIn, ServiceIn

FRONTEND_PUBLIC = Path("../psy-d-fe/public")
UPLOAD_DIR = Path("uploads/images")

# Old field name inside a single type -> new field holding a media id.
IMAGE_FIELDS = {
    "hero": "hero_image_id",       # header.hero
    "logo": "logo_id",             # header.logo
    "background": "background_id", # contact.background
}

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

def sniff_mime(data: bytes, declared: str) -> str:
    """Trust the file's first bytes over its label: some uploads in the store
    are JPEGs labelled image/png."""
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[8:12] == b"WEBP":
        return "image/webp"
    return declared


def read_image_bytes(url: str) -> tuple[bytes, str]:
    """Return (file bytes, mime type) for a data: URL or a /demo-media/ path."""
    if url.startswith("data:"):
        # "data:image/png;base64,iVBORw0..." -> header | payload
        header, payload = url.split(",", 1)
        declared = header[len("data:"):].split(";")[0]
        data = base64.b64decode(payload)
    else:
        # "/demo-media/bg1.jpg" -> ../psy-d-fe/public/demo-media/bg1.jpg
        path = FRONTEND_PUBLIC / url.lstrip("/")
        data = path.read_bytes()
        declared = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return data, sniff_mime(data, declared)


class ImageImporter:
    """Turns image objects from the JSON into media ids, storing each unique
    image only once. Remembers the files it wrote so they can be removed if
    the import fails."""

    def __init__(self, db: Session, commit: bool):
        self.db = db
        self.commit = commit
        self.by_fingerprint: dict[str, int] = {}  # sha256 of bytes -> media id
        self.written_files: list[Path] = []
        self.duplicates = 0

    def import_image(self, asset: Optional[dict]) -> Optional[int]:
        if not asset or not asset.get("url"):
            return None

        data, mime = read_image_bytes(asset["url"])
        digest = hashlib.sha256(data).hexdigest()
        if digest in self.by_fingerprint:
            self.duplicates += 1
            return self.by_fingerprint[digest]

        filename = f"{uuid.uuid4()}.{EXTENSIONS.get(mime, 'bin')}"
        if self.commit:
            file_path = UPLOAD_DIR / filename
            file_path.write_bytes(data)
            self.written_files.append(file_path)

        media = Media(
            filename=asset.get("name") or filename,
            url=f"/uploads/images/{filename}",
            mime_type=mime,
            width=asset.get("width"),
            height=asset.get("height"),
        )
        self.db.add(media)
        self.db.flush()  # sends the INSERT now so media.id is known (not committed yet)

        self.by_fingerprint[digest] = media.id
        print(f"  image   #{media.id:<4} {mime:11} {len(data):>9,} bytes  {media.filename}")
        return media.id

    def delete_written_files(self) -> None:
        for path in self.written_files:
            path.unlink(missing_ok=True)


def first_image(images: Optional[list]) -> Optional[dict]:
    """Collections stored images as a list: [ {...} ] or null."""
    return images[0] if images else None


def parse_time(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


# ---------------------------------------------------------------------------
# Content
# ---------------------------------------------------------------------------

def import_settings(db: Session, images: ImageImporter, single: dict) -> None:
    for key, old_data in single.items():
        schema = SETTINGS_SCHEMAS.get(key)
        if schema is None:
            print(f"  SKIP settings '{key}': no schema for it")
            continue

        data = dict(old_data)  # copy, so the original dict isn't changed
        for old_field, new_field in IMAGE_FIELDS.items():
            if old_field in data:
                data[new_field] = images.import_image(data.pop(old_field))

        # Same validation as PUT /cms/settings/{key}: unknown fields fail here.
        validated = schema.model_validate(data)
        db.add(SiteSettings(key=key, data=validated.model_dump()))
        print(f"  settings {key}")


def import_rows(db: Session, images: ImageImporter, rows: list, model, schema, text_field: str) -> None:
    for position, row in enumerate(rows):
        validated = schema.model_validate({
            text_field: row.get(text_field, ""),
            "image_id": images.import_image(first_image(row.get("image"))),
            "position": position,
        })
        db.add(model(
            **validated.model_dump(),
            created_at=parse_time(row.get("created_at")),
            updated_at=parse_time(row.get("updated_at")),
        ))
        print(f"  {model.__tablename__[:-1]:8} #{position} {row.get(text_field, '')[:50]}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    # The Windows console defaults to cp1252, which can't print ă/ș/ț.
    sys.stdout.reconfigure(encoding="utf-8")

    args = sys.argv[1:]
    paths = [a for a in args if not a.startswith("--")]
    commit = "--commit" in args
    replace = "--replace" in args
    if len(paths) != 1:
        print(__doc__)
        sys.exit(1)

    with open(paths[0], encoding="utf-8") as f:
        store = json.load(f)

    db = SessionLocal()
    images = ImageImporter(db, commit=commit)
    try:
        content_models = (SiteSettings, Services, Dividers)
        existing = {m.__tablename__: db.query(m).count() for m in content_models}
        if any(existing.values()):
            if not replace:
                print(f"Tables already have rows: {existing}")
                print("Re-run with --replace to delete them first.")
                sys.exit(1)
            for model in content_models:
                db.query(model).delete()
            print(f"Deleted existing rows: {existing}")

        if commit:
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

        print("Media library:")
        for asset in store.get("media", []):
            images.import_image(asset)

        print("Single types:")
        import_settings(db, images, store.get("single", {}))

        collections = store.get("collections", {})
        print("Services:")
        import_rows(db, images, collections.get("service", []), Services, ServiceIn, "title")
        print("Dividers:")
        import_rows(db, images, collections.get("divider", []), Dividers, DividerIn, "text")

        print(f"\n{len(images.by_fingerprint)} unique images "
              f"({images.duplicates} duplicate references reused)")

        if commit:
            db.commit()
            print("Committed.")
        else:
            db.rollback()
            print("DRY RUN: nothing was saved. Add --commit to import.")
    except BaseException:
        db.rollback()
        images.delete_written_files()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
