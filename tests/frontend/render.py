"""Render application markup without starting Flask or its dependencies."""
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined


def url_for(endpoint, filename=None, **kwargs):
    return f"/static/{filename}" if filename else f"/{endpoint}"


templates = Path(__file__).resolve().parents[2] / "app" / "templates"
env = Environment(loader=FileSystemLoader(templates), autoescape=True,
                  undefined=StrictUndefined)
env.globals.update(url_for=url_for, max_upload_bytes=104857600,
                   kibana=dict(embed_url="/embed", dashboard_url="/dashboard"))
print(json.dumps({path.stem: env.get_template(path.name).render()
                  for path in templates.glob("*.html")}))
