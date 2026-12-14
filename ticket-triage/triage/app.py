"""Web app: a request form, a webhook endpoint and a small dashboard.

Run with:  python -m triage serve   (then open http://127.0.0.1:8000)
"""

from __future__ import annotations

from html import escape

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .config import Settings
from .models import ProcessedTicket, TicketIn
from .pipeline import Pipeline

STYLE = """
<style>
  body { font-family: system-ui, sans-serif; max-width: 960px; margin: 2rem auto; padding: 0 1rem; color: #1f2933; }
  h1 { font-size: 1.5rem; } a { color: #2457a6; }
  label { display: block; margin-top: .8rem; font-weight: 600; }
  input, textarea { width: 100%; padding: .5rem; font: inherit; border: 1px solid #c3ccd6; border-radius: 6px; }
  textarea { min-height: 8rem; }
  button { margin-top: 1rem; padding: .6rem 1.2rem; font: inherit; border: 0; border-radius: 6px; background: #2457a6; color: #fff; cursor: pointer; }
  .card { border: 1px solid #d9e0e7; border-radius: 8px; padding: 1rem; margin-top: 1rem; }
  .tiles { display: flex; gap: .8rem; flex-wrap: wrap; }
  .tile { border: 1px solid #d9e0e7; border-radius: 8px; padding: .6rem 1rem; min-width: 6rem; }
  .tile b { display: block; font-size: 1.4rem; }
  table { width: 100%; border-collapse: collapse; margin-top: 1rem; font-size: .9rem; }
  th, td { text-align: left; padding: .4rem; border-bottom: 1px solid #e4e9ee; vertical-align: top; }
  .P1 { color: #b42318; font-weight: 700; } .P2 { color: #b54708; font-weight: 700; }
  .muted { color: #66788a; font-size: .9rem; }
  .nowrap { white-space: nowrap; }
</style>
"""

FORM_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>IT help request</title>{style}</head>
<body>
<h1>IT help request</h1>
<p class="muted">Demo form. Your text is triaged by AI and turned into a ticket. <a href="/dashboard">Dashboard</a></p>
<form id="f">
  <label for="requester">Your name or email</label><input id="requester" name="requester">
  <label for="subject">Subject</label><input id="subject" name="subject">
  <label for="body">Describe the problem or request</label><textarea id="body" name="body" required></textarea>
  <button type="submit">Send</button>
</form>
<div id="out"></div>
<script>
document.getElementById('f').addEventListener('submit', async (e) => {{
  e.preventDefault();
  const out = document.getElementById('out');
  out.innerHTML = '<p class="muted">Triaging…</p>';
  const data = Object.fromEntries(new FormData(e.target));
  data.source = 'form';
  const res = await fetch('/api/tickets', {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(data)}});
  const j = await res.json();
  if (!res.ok) {{ out.textContent = 'Error: ' + JSON.stringify(j); return; }}
  const t = j.triage, ext = j.external;
  const card = document.createElement('div'); card.className = 'card';
  const rows = [
    ['Ticket', ext ? ext.key : 'not created'], ['Priority', t.priority], ['Team', t.team],
    ['Category', t.category + ' (' + t.ticket_type + ')'], ['Summary', t.summary],
    ['Reply to you', t.suggested_reply], ['Needs human review', t.needs_human ? 'yes' : 'no'],
  ];
  for (const [k, v] of rows) {{
    const p = document.createElement('p'); const b = document.createElement('b');
    b.textContent = k + ': '; p.append(b, document.createTextNode(v)); card.append(p);
  }}
  out.replaceChildren(card);
}});
</script>
</body></html>
"""


def _tiles(counts: dict[str, int]) -> str:
    if not counts:
        return '<p class="muted">No tickets yet.</p>'
    return '<div class="tiles">' + "".join(
        f'<div class="tile"><b>{n}</b>{escape(str(k))}</div>' for k, n in counts.items()
    ) + "</div>"


def create_app(pipeline: Pipeline | None = None) -> FastAPI:
    app = FastAPI(title="AI ticket triage")
    state: dict[str, Pipeline] = {}

    def get_pipeline() -> Pipeline:
        if "p" not in state:
            state["p"] = pipeline or Pipeline(Settings.from_env())
        return state["p"]

    @app.get("/health")
    def health() -> dict:
        p = get_pipeline()
        return {"status": "ok", "classifier": p.classifier.name, "ticket_system": p.ticket_system.name}

    @app.post("/api/tickets", response_model=ProcessedTicket)
    def create_ticket(ticket: TicketIn) -> ProcessedTicket:
        """Webhook endpoint: Power Automate, n8n, an email forwarder or the form posts here."""
        return get_pipeline().process(ticket)

    @app.get("/api/tickets")
    def list_tickets(limit: int = 50) -> list[dict]:
        return get_pipeline().store.recent(limit)

    @app.get("/", response_class=HTMLResponse)
    def form() -> str:
        return FORM_PAGE.format(style=STYLE)

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard() -> str:
        store = get_pipeline().store
        rows = "".join(
            "<tr>"
            f"<td>{r['id']}</td><td class='{escape(r['priority'])}'>{escape(r['priority'])}</td>"
            f"<td>{escape(r['title'])}<div class='muted'>{escape(r['summary'])}</div></td>"
            f"<td>{escape(r['category'])}</td><td>{escape(r['team'])}</td>"
            f"<td class='nowrap'>{escape(r['external_key'] or '-')}</td><td>{'yes' if r['needs_human'] else ''}</td>"
            "</tr>"
            for r in store.recent(50)
        )
        human = sum(1 for r in store.recent(1000) if r["needs_human"])
        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Triage dashboard</title>{STYLE}</head>
<body>
<h1>Triage dashboard</h1>
<p class="muted">{store.total()} tickets · {human} flagged for human review · <a href="/">New request</a></p>
<h2>By priority</h2>{_tiles(store.counts("priority"))}
<h2>By category</h2>{_tiles(store.counts("category"))}
<h2>Latest tickets</h2>
<table><tr><th>#</th><th>Priority</th><th>Title</th><th>Category</th><th>Team</th><th>Ticket</th><th>Human?</th></tr>
{rows}</table>
</body></html>"""

    return app


app = create_app()
