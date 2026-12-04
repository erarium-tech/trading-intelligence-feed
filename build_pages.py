"""Package only the four validated public JSON snapshots and a plain HTML index."""
import html
import json
from pathlib import Path

from mirror import ROUTES, Rejected, instant, serial, validate

PUBLIC_FILES = {"europe.json", "usa.json", "quant.json", "latest.json", "index.html"}


def build(root=None, destination=None, now=None):
    root = Path(root or Path(__file__).parent).resolve()
    destination = Path(destination or root / ".pages").resolve()
    if destination == root or not destination.is_relative_to(root):
        raise Rejected("invalid_pages_destination")
    snapshots = {}
    for path, session in ROUTES.items():
        source = root / (path + ".json")
        if source.is_symlink():
            raise Rejected("symlink_not_publishable")
        snapshots[path] = validate(json.loads(source.read_text("utf-8")), session, now)
    source = root / "latest.json"
    if source.is_symlink():
        raise Rejected("symlink_not_publishable")
    latest = json.loads(source.read_text("utf-8"))
    session = latest.get("session")
    if session not in ROUTES.values():
        raise Rejected("invalid_latest_session")
    latest = validate(latest, session, now)
    newest = max(instant(value["generated_at"]) for value in snapshots.values())
    if latest not in snapshots.values() or instant(latest["generated_at"]) != newest:
        raise Rejected("inconsistent_latest")
    snapshots["latest"] = latest
    destination.mkdir(exist_ok=True)
    if any(p.name not in PUBLIC_FILES or p.is_symlink() or not p.is_file()
           for p in destination.iterdir()):
        raise Rejected("unexpected_pages_content")
    rows = []
    for path, payload in snapshots.items():
        filename = path + ".json"
        (destination / filename).write_text(serial(payload), "utf-8")
        rows.append("<tr><td><a href=\"" + filename + "\">" + html.escape(filename)
                    + "</a></td><td>" + html.escape(payload["session"])
                    + "</td><td>" + html.escape(payload["generated_at"])
                    + "</td><td>" + html.escape(payload["last_expected_session"])
                    + "</td></tr>")
    index = """<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Trading Intelligence — feed pubblico filtrato</title>
<style>body{font:18px system-ui,sans-serif;line-height:1.55;max-width:72rem;margin:2rem auto;padding:0 1rem;color:#17233a;background:#fff}table{border-collapse:collapse;display:block;overflow:auto}td,th{text-align:left;padding:.6rem;border-bottom:1px solid #ccd3de}a{color:#0645ad}</style></head>
<body><h1>Trading Intelligence — feed pubblico filtrato</h1>
<p>Snapshot giornalieri preliminari, soltanto per ricerca. Nessun ordine autorizzato.</p>
<p>La data di generazione della fonte resta invariata: oltre 30 minuti il report serve soltanto come contesto storico. L'ora della pagina o del download non rinnova i dati. Verificare sempre sessione, date, anomalie e copertura; nessuna validazione indipendente è certificata dal mirror.</p>
<table><thead><tr><th>File JSON</th><th>Fascia</th><th>Generato dalla fonte (UTC)</th><th>Ultima seduta attesa</th></tr></thead><tbody>
""" + "\n".join(rows) + """
</tbody></table><p>latest.json contiene soltanto l'ultima fascia pubblicata e non sostituisce una diversa fascia richiesta dallo scanner.</p>
<p>Le opzioni sono preliminari e non eseguibili. Le barre hanno precisione di seduta, non intraday. Restano valide tutte le regole Hybrid v1.4, il fallback web e la selettività degli alert.</p>
</body></html>
"""
    (destination / "index.html").write_text(index, "utf-8")
    if {p.name for p in destination.iterdir()} != PUBLIC_FILES:
        raise Rejected("incomplete_pages_package")
    print("Pages package: four public JSON snapshots and index.html only")
    return destination


if __name__ == "__main__":
    try:
        build()
    except (Rejected, OSError, json.JSONDecodeError) as exc:
        print("Pages package failed: " + (str(exc) if isinstance(exc, Rejected) else type(exc).__name__))
        raise SystemExit(1) from None

