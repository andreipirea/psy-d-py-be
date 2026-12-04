from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from starlette import status
from pydantic import ValidationError
from app.schemas import SETTINGS_SCHEMAS, MediaOut, ServiceIn, ServiceOut, DividerIn, DividerOut

from app.models import Media, Posts, SiteSettings, Services, Dividers
from app.routes.posts import admin_dependency, save_image, delete_image_file, db_dependency
from sqlalchemy import func
from sqlalchemy.orm import Session

router = APIRouter(prefix="/cms", tags=["cms"])

def get_schema_or_404(key: str):
    schema_class = SETTINGS_SCHEMAS.get(key)
    if schema_class is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Settings schema '{key}' not found")
    return schema_class

def ensure_media_exists(db: Session, image_id: Optional[int]) -> None:
    if image_id is not None and db.get(Media, image_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Image not found")

def get_or_404(db: Session, model, row_id: int):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{model.__name__} not found",
        )
    return row


def next_position(db: Session, model) -> int:
    """One past the highest position, so a new entry goes to the end of the list."""
    highest = db.query(func.max(model.position)).scalar()
    return 0 if highest is None else highest + 1


def values_for_create(db: Session, model, data) -> dict:
    values = data.model_dump()
    if values["position"] is None:
        values["position"] = next_position(db, model)
    return values


def values_for_update(data) -> dict:
    values = data.model_dump()
    if values["position"] is None:
        del values["position"]  # not sent -> keep the current position
    return values


def media_for(db: Session, data: dict) -> dict:
    """The media rows referenced by a settings dict (every `..._id` field),
    keyed by id as a string, so the frontend gets URLs without extra requests."""
    ids = [value for key, value in data.items() if key.endswith("_id") and isinstance(value, int)]
    if not ids:
        return {}
    rows = db.query(Media).filter(Media.id.in_(ids)).all()
    return {str(m.id): MediaOut.model_validate(m).model_dump() for m in rows}


@router.get("/media", status_code=status.HTTP_200_OK)
async def list_media(user: admin_dependency, db: db_dependency):
    media_items = db.query(Media).order_by(Media.created_at.desc()).all()
    return {"media": media_items}


@router.post("/media", status_code=status.HTTP_201_CREATED)
async def upload_media(
    user: admin_dependency,
    db: db_dependency,
    file: UploadFile = File(...),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
):
    image_path = save_image(file)

    url = "/" + image_path.replace("\\", "/")

    new_media = Media(
        filename=file.filename,
        url=url,
        mime_type=file.content_type,
        width=width,
        height=height,
    )

    db.add(new_media)
    db.commit()
    db.refresh(new_media)
    return {"media": new_media}


@router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media(media_id: int, user: admin_dependency, db: db_dependency):
    media = get_or_404(db, Media, media_id)
    url = media.url
    # Services/dividers using it get image_id = NULL (ondelete="SET NULL").
    db.delete(media)
    db.commit()
    delete_image_file(url)  # only after the row is gone for good


@router.get("/settings/{key}", status_code=status.HTTP_200_OK)
async def get_settings(key:str, db: db_dependency):
    schema = get_schema_or_404(key)
    row = db.get(SiteSettings, key)
    if row is None:
        data = schema().model_dump()
    else:
        data = row.data

    return {"key": key, "data": data, "media": media_for(db, data)}


@router.put("/settings/{key}", status_code=status.HTTP_200_OK)
async def save_settings(key: str, payload: dict, user: admin_dependency, db: db_dependency):
    schema = get_schema_or_404(key)
    try:
        validated_data = schema.model_validate(payload)
    except ValidationError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=e.errors())

    row = db.get(SiteSettings, key)
    if row is None:
        row = SiteSettings(key=key, data=validated_data.model_dump())
        db.add(row)
    else:
        row.data = validated_data.model_dump()
    db.commit()
    db.refresh(row)
    return {"key": key, "data": row.data, "media": media_for(db, row.data)}


@router.get("/stats", status_code=status.HTTP_200_OK)
async def get_stats(user: admin_dependency, db: db_dependency):
    return {"stats": [
        {"label": "Posts", "value": db.query(Posts).filter(Posts.deleted_at.is_(None)).count()},
        {"label": "Services", "value": db.query(Services).count()},
        {"label": "Dividers", "value": db.query(Dividers).count()},
        {"label": "Media assets", "value": db.query(Media).count()},
    ]}


@router.get("/services", response_model=list[ServiceOut])
async def list_services(db: db_dependency):
    services = db.query(Services).order_by(Services.position, Services.id).all()
    return services


@router.get("/services/{service_id}", response_model=ServiceOut)
async def get_service(service_id: int, db: db_dependency):
    return get_or_404(db, Services, service_id)


@router.post("/services", status_code=status.HTTP_201_CREATED, response_model=ServiceOut)
async def create_service(data: ServiceIn, user: admin_dependency, db: db_dependency):
    ensure_media_exists(db, data.image_id)
    new_service = Services(**values_for_create(db, Services, data))
    db.add(new_service)
    db.commit()
    db.refresh(new_service)
    return new_service


@router.put("/services/{service_id}", response_model=ServiceOut)
async def update_service(service_id: int, data: ServiceIn, user: admin_dependency, db: db_dependency):
    service = get_or_404(db, Services, service_id)
    ensure_media_exists(db, data.image_id)
    for key, value in values_for_update(data).items():
        setattr(service, key, value)
    db.commit()
    db.refresh(service)
    return service


@router.delete("/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service(service_id: int, user: admin_dependency, db: db_dependency):
    service = get_or_404(db, Services, service_id)
    db.delete(service)
    db.commit()


@router.get("/dividers", response_model=list[DividerOut])
async def list_dividers(db: db_dependency):
    dividers = db.query(Dividers).order_by(Dividers.position, Dividers.id).all()
    return dividers


@router.get("/dividers/{divider_id}", response_model=DividerOut)
async def get_divider(divider_id: int, db: db_dependency):
    return get_or_404(db, Dividers, divider_id)


@router.post("/dividers", status_code=status.HTTP_201_CREATED, response_model=DividerOut)
async def create_divider(data: DividerIn, user: admin_dependency, db: db_dependency):
    ensure_media_exists(db, data.image_id)
    new_divider = Dividers(**values_for_create(db, Dividers, data))
    db.add(new_divider)
    db.commit()
    db.refresh(new_divider)
    return new_divider


@router.put("/dividers/{divider_id}", response_model=DividerOut)
async def update_divider(divider_id: int, data: DividerIn, user: admin_dependency, db: db_dependency):
    divider = get_or_404(db, Dividers, divider_id)
    ensure_media_exists(db, data.image_id)
    for key, value in values_for_update(data).items():
        setattr(divider, key, value)
    db.commit()
    db.refresh(divider)
    return divider


@router.delete("/dividers/{divider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_divider(divider_id: int, user: admin_dependency, db: db_dependency):
    divider = get_or_404(db, Dividers, divider_id)
    db.delete(divider)
    db.commit()
