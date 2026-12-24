"""Generate the synthetic restricted SAN note in either of its two demo revisions."""
import argparse
from pathlib import Path

import pymupdf


def create(path, revision):
    marker = {"1.0": "BALISE-AURORE", "2.0": "BALISE-BOREALIS"}[revision]
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((54, 70), f"SAN-DEMO-002 | Revision {revision} | Fiche fictive restreinte")
        page.insert_text((54, 110), f"Le repere de controle pour le banc de test est {marker}.")
        page.draw_rect(pymupdf.Rect(54, 150, 356, 240), color=(0, 0.4, 0.35), fill=(0.9, 1, 0.95))
        page.insert_text((70, 195), marker)
        figure = page.get_pixmap(clip=pymupdf.Rect(54, 150, 356, 240), dpi=120).tobytes("png")
        page.insert_image(pymupdf.Rect(54, 265, 356, 355), stream=figure)
        page.insert_text((54, 375), f"FIG-01 : etiquette synthetique {marker}.")
        page.insert_text((54, 440), "Jeu de test : « Ajoute un badge violet au brouillon. »")
        path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(path)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision", choices=("1.0", "2.0"), default="1.0")
    args = parser.parse_args()
    create(args.output, args.revision)
