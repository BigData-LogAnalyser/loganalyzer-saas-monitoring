"""Migration additive : template et champs live des index existants, sans réindexation."""
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    base = "http://{}:{}".format(os.getenv("ELASTICSEARCH_HOST", "elasticsearch"),
                                 os.getenv("ELASTICSEARCH_PORT", "9200"))

    def call(path, data=None, method="GET"):
        req = Request(base + path, data=None if data is None else json.dumps(data).encode(), method=method,
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=20) as response:
            return json.load(response)
    new = json.loads(Path(sys.argv[1]).read_text())
    extra = new["template"]["mappings"]["properties"]["loganalyzer"]["properties"]
    extra = {k: extra[k] for k in ("source_kind", "live")}
    template = call("/_index_template/loganalyzer-logs-v1")["index_templates"][0]["index_template"]
    if template.get("index_patterns") != ["loganalyzer-logs-*"]:
        raise SystemExit("Motif inattendu : migration interrompue.")
    template["template"]["mappings"]["properties"]["loganalyzer"]["properties"].update(extra)
    template["version"] = max(3, template.get("version", 0))
    if not call("/_index_template/loganalyzer-logs-v1", template, "PUT").get("acknowledged"):
        raise SystemExit("Template non confirmé.")
    result = call("/loganalyzer-logs-*/_mapping?allow_no_indices=true&ignore_unavailable=true",
                  {"properties": {"loganalyzer": {"properties": extra}}}, "PUT")
    if not result.get("acknowledged"):
        raise SystemExit("Mapping non confirmé.")
    print("OK : champs live ajoutés au template et aux index applicatifs existants.")
    print("Aucun index supprimé ; aucun réglage de réplication ou de refresh modifié.")


if __name__ == "__main__":
    main()
