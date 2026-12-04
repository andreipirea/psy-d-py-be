from typing import Optional
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class HeroSettings(StrictModel):
    title: str = ""
    subtitle: str = ""


class ServicesDescriptionSettings(StrictModel):
    title: str = ""
    description: str = ""


class HeaderSettings(StrictModel):
    title: str = ""
    subtitle: str = ""
    logo_id: Optional[int] = None
    hero_image_id: Optional[int] = None


class FooterSettings(StrictModel):
    name: str = ""
    subtitle: str = ""
    services_title: str = ""
    contact_title: str = ""
    phone: str = ""
    email: str = ""
    facebook_url: str = ""
    linkedin_url: str = ""
    copyright: str = ""


class ContactSettings(StrictModel):
    title: str = ""
    content: str = ""
    phone: str = ""
    schedule: str = ""
    form_title: str = ""
    form_heading: str = ""
    success_message: str = ""
    error_message: str = ""
    facebook_label: str = ""
    linkedin_label: str = ""
    background_id: Optional[int] = None


class MediaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    url: str
    filename: str
    width: Optional[int] = None
    height: Optional[int] = None


class ServiceIn(StrictModel):
    title: str = Field(min_length=1, max_length=255)
    image_id: Optional[int] = None
    position: Optional[int] = None  # None: append on create, keep on update


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    position: int
    created_at: datetime
    updated_at: datetime
    image: Optional[MediaOut] = None


class DividerIn(StrictModel):
    text: str = Field(min_length=1)
    image_id: Optional[int] = None
    position: Optional[int] = None  # None: append on create, keep on update


class DividerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    text: str
    position: int
    created_at: datetime
    updated_at: datetime
    image: Optional[MediaOut] = None

SETTINGS_SCHEMAS = {
    "hero": HeroSettings,
    "services-description": ServicesDescriptionSettings,
    "header": HeaderSettings,
    "footer": FooterSettings,
    "contact": ContactSettings,
}