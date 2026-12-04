from dataclasses import dataclass, field


@dataclass
class Chapter:
    filename: str
    title: str
    url: str
    stylesheets: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)


@dataclass
class Book:
    identifier: str
    title: str
    authors: list[str]
    language: str
    cover_url: str | None
    chapters: list[Chapter]
    toc: list[dict]
