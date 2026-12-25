import os
import re
import subprocess
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

from .processing import remaining

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("MAINTIDOC_DATA", ROOT / ".maintidoc")).resolve()
MANUAL = ROOT / "data" / "Manuel_Maintenance_SAN_Projet_Integrateur.pdf"
DOCUMENT = "SAN-MAN-001"
EQUIPMENT = "SAN-LAB-2000"
CLIMATE_DOCUMENT = "CLIM-DOC-001"
CLIMATE_EQUIPMENT = "CLIM-LAB-1000"
EQUIPMENT_DOCUMENTS = {EQUIPMENT: DOCUMENT, CLIMATE_EQUIPMENT: CLIMATE_DOCUMENT}
FACT_REFERENCE = re.compile(r"\bREF-\d{4}\b", re.I)
EXTRACTION_VERSION = 3

TABLES = {
    2: [(142, 307, "PERIMETRE")],
    3: [(337, 478, "LEXIQUE-FC")],
    4: [(351, 467, "COMPOSANTS")],
    5: [(351, 492, "ALARM-TAB-01")],
    6: [(505, 621, "AUTORISATIONS")],
    7: [(93, 209, "HISTORIQUE"), (257, 398, "EXEMPLE-TICKET")],
}
PROCEDURES = {3: (503, 581, "DIAG-FC-01"), 4: (492, 549, "DISC-02"),
              6: (349, 422, "PROC-SAN-01")}


def read_ocr(image: bytes, mode: str = "6") -> str:
    try:
        result = subprocess.run(
            [os.getenv("TESSERACT", "tesseract"), "stdin", "stdout", "-l",
             os.getenv("OCR_LANG", "fra+eng"), "--psm", mode],
            input=image, capture_output=True, check=True, timeout=remaining(25),
        )
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Tesseract a refusé l’image. {detail}") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Le délai de reconnaissance du texte de l’image est dépassé.") from error
    return result.stdout.decode("utf-8").strip()


def read_photo_ocr(photo):
    with Image.open(BytesIO(photo)) as image:
        if max(image.size) < 760:
            image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="PNG")
            photo = output.getvalue()
    return read_ocr(photo, "11")


def tidy(text: str) -> str:
    return " ".join(text.split())


def normalize_photo(upload):
    with Image.open(upload) as image:
        if image.width * image.height > 24_000_000:
            raise ValueError("La photo dépasse 24 mégapixels.")
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1280, 1280))
        output = BytesIO()
        image.save(output, format="JPEG", quality=88)
        return output.getvalue()


def extract(path: Path, assets: Path, ocr=read_ocr, *, document_id=DOCUMENT,
            revision=None) -> list[dict]:
    assets.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(path) as doc:
        cover = doc[0].get_text()
        if not cover.strip():
            cover = ocr(doc[0].get_pixmap(dpi=180).tobytes("png"))
        if document_id not in cover:
            raise ValueError(f"Identifiant {document_id} absent de la couverture.")
        printed_revision = re.search(r"R[eé]vision\s+([\w.-]+)", cover, re.I)
        if not printed_revision or (revision and printed_revision[1] != revision):
            raise ValueError("La révision doit correspondre à celle de la couverture.")
        revision = printed_revision[1]
        is_san = document_id == DOCUMENT
        equipment = EQUIPMENT
        declared = re.search(r"^Equipement documentaire\s*:\s*([A-Z0-9-]+)\s*$", cover, re.M)
        if declared:
            equipment = declared[1]
            if equipment not in EQUIPMENT_DOCUMENTS or (is_san and equipment != EQUIPMENT):
                raise ValueError("Famille d’équipement documentaire invalide.")
        rows = []
        for page in doc:
            number = page.number + 1
            if is_san and number >= 8:
                # The supplied manual ends with a separator and a reference index.
                continue
            blocks = [b for b in page.get_text("blocks", sort=True)
                      if b[6] == 0 and (not is_san or b[1] < 800)]
            heading = tidy(blocks[0][4]) if blocks else f"Page {number}"

            def add(element, kind, text, **extra):
                rows.append(dict(document_id=document_id, revision=revision,
                                 equipment_id=equipment, filename=path.name, page=number,
                                 element_id=element, kind=kind, heading=heading,
                                 text=tidy(text), **extra))

            if not blocks:
                pixmap = page.get_pixmap(dpi=180)
                text = ocr(pixmap.tobytes("png"))
                if text:
                    add(f"OCR-P{number}", "ocr", text)
                continue

            excluded = []
            for top, bottom, table in TABLES.get(number, []) if is_san else ():
                table_rows = [b[4].strip().splitlines() for b in blocks if top <= b[1] < bottom]
                if not table_rows:
                    continue
                headers, *values = table_rows
                preceding = [b for b in blocks if 0 <= top - b[3] <= 24]
                table_title = tidy(preceding[-1][4]) if preceding else ""
                for index, cells in enumerate(values, 1):
                    if len(cells) != len(headers):
                        raise ValueError(f"Colonnes inattendues dans {table}, page {number}.")
                    record = dict(zip(headers, cells))
                    element = cells[0] if re.fullmatch(r"(AL|INC)-\d+", cells[0]) else f"{table}-{index}"
                    add(element, "table", f"{table} | " + " | ".join(
                        f"{key}: {value}" for key, value in record.items()), table=record,
                        table_id=table, table_title=table_title, table_row=index)
                excluded.append((top, bottom))

            if is_san and number in PROCEDURES:
                top, bottom, element = PROCEDURES[number]
                # Coordinates are annotated to the nearest point. Include the actual heading.
                section = [b[4] for b in blocks if top - 0.5 <= b[1] < bottom]
                if len(section) < 2:
                    raise ValueError(f"Procédure incomplète {element}, page {number}.")
                add(element, "procedure", " ".join(section), procedure_title=tidy(section[0]))
                # Keep legacy P3/P4/P6 paragraph IDs, including their standalone headings.
                excluded.append((top, bottom))

            for image in page.get_image_info():
                if is_san and not 2 <= number <= 6:
                    continue
                rect = pymupdf.Rect(image["bbox"])
                captions = [b for b in blocks if rect.y1 <= b[1] <= rect.y1 + 30]
                caption = tidy(" ".join(b[4] for b in captions))
                match = re.match(r"FIG-\d+", caption)
                if not match:
                    continue
                filename = f"{match[0]}.png" if is_san else f"p{number}-{match[0]}.png"
                raw = page.get_pixmap(clip=rect, dpi=160).tobytes("png")
                (assets / filename).write_bytes(raw)
                labels = ocr(raw, "11")
                add(match[0], "figure", caption + (f" | OCR: {labels}" if labels else ""),
                    image=filename, figure_caption=caption)
                excluded.extend((b[1], b[3]) for b in captions)

            # The example questions are acceptance data rather than retrieval evidence.
            if is_san and number == 7:
                excluded.append((425, 800))
            paragraphs = []
            end = 0
            for block in blocks:
                if any(top <= block[1] <= bottom for top, bottom in excluded):
                    continue
                if not paragraphs or block[1] - end > 8:
                    paragraphs.append("")
                paragraphs[-1] += " " + block[4]
                end = block[3]
            for index, paragraph in enumerate(paragraphs, 1):
                content = tidy(paragraph)
                reference = FACT_REFERENCE.match(content)
                if reference and content[reference.end():].startswith(" : "):
                    add(reference[0].upper(), "fact", content)
                else:
                    add(f"P{number}-{index}", "text", content)
    return rows
