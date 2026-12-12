"""Machine contract for the read-only public catalog. No generated file to refresh."""


def description(origin, kinds, routes):
    string = {"type": "string"}
    integer = {"type": "integer", "minimum": 0}
    uri = {"type": "string", "format": "uri"}

    def obj(**fields):
        return {"type": "object", "properties": fields, "required": list(fields)}

    def array(item):
        return {"type": "array", "items": item}

    def ref(name):
        return {"$ref": "#/components/schemas/" + name}

    def page(item):
        return obj(items=array(item), limit=integer, offset=integer, total=integer)

    def param(name, schema, text, *, required=False, location="query"):
        return {"name": name, "in": location, "required": required, "description": text, "schema": schema}

    def paging(default, maximum):
        return [param("limit", {"type": "integer", "minimum": 1, "maximum": maximum, "default": default},
                      "Records per page (connections for fetch)."),
                param("offset", {**integer, "default": 0}, "Zero-based offset. Continue until total is reached.")]

    def operation(name, summary, response, params=(), *, markdown=False, errors=()):
        content = {"application/json": {"schema": response}}
        if markdown:
            content["text/markdown"] = {"schema": string}
        responses = {"200": {"description": "Public record data", "content": content}}
        for status in errors:
            responses[str(status)] = {"description": "Invalid request" if status == 400 else "Record not found"}
        return {"get": {"operationId": name, "summary": summary, "parameters": list(params),
                        "responses": responses}}

    kind = {**string, "enum": sorted(kinds)}
    representation = param("format", {**string, "enum": ["json", "markdown", "md"], "default": "json"},
                           "Overrides the Accept header (application/json or text/markdown).")
    summary = obj(id=string, kind=kind, title=string, description=string, url=uri)
    identifiers = array(obj(namespace=string, value=string))
    record = obj(**summary["properties"], identifiers=identifiers, text=string,
                 metadata={"type": "object", "additionalProperties": True,
                           "description": "Kind-specific. Authored publications include bibtex; Works link version_ids, figures, questions and impacts where available."})
    evidence = obj(span=string, source={"type": ["object", "null"],
                                        "properties": {"id": string, "title": string, "url": uri}})
    connection = obj(id=string, direction={**string, "enum": ["incoming", "outgoing"]},
                     object=ref("Summary"), statement=string, evidence=array(evidence))
    hits = page(ref("Summary"))
    hits["properties"]["match_mode"] = {**string, "enum": ["identifier", "all_terms", "partial", "none"]}
    counts = {"type": "object", "additionalProperties": integer}
    path = [param("route_kind", {**string, "enum": sorted(routes)}, "URL prefix, e.g. author for person.",
                  required=True, location="path"),
            param("slug", string, "Slug from the canonical record URL.", required=True, location="path")]
    neighbor = obj(kind=kind, label=string, description=string, path=string, identifiers=identifiers)
    relation = obj(**{**connection["properties"], "object": neighbor})
    return {
        "openapi": "3.1.0",
        "info": {"title": "Sina Booeshaghi’s public catalog", "version": "1.0.0",
                 "description": "Search, then fetch by id for sources. Work groups versions: cite the publication, not the grouping. No authentication."},
        "servers": [{"url": origin}],
        "paths": {
            "/api/search": operation("search", "Search by q or enumerate by kind. Supply at least one.", hits, [
                param("q", string, "Task, phrase, DOI, ORCID, record URL or ID."),
                param("kind", kind, "Use software for tools, impact for documented downstream uses."),
                param("scope", {**string, "enum": ["authored"]}, "Only with kind=work. Excludes citing works."),
                *paging(20, 50), representation], markdown=True, errors=(400,)),
            "/api/fetch": operation("fetch", "Read one record with a page of its connections.",
                obj(object=ref("Record"), connections=page(ref("Connection"))),
                [param("id", string, "Exact id from search.", required=True), *paging(100, 200), representation],
                markdown=True, errors=(400, 404)),
            "/api/stats": operation("stats", "Count objects by kind and all connections.",
                                    obj(objects=counts, connections=integer)),
            "/api/objects/{route_kind}/{slug}": operation("objectByRoute", "Inspect an indexed object.",
                obj(object=neighbor, relation_counts=counts), path, errors=(404,)),
            "/api/objects/{route_kind}/{slug}/relations": operation("relations", "Inspect related objects.",
                page(relation), [*path, param("kind", kind, "Filter by neighbor kind."), *paging(100, 200)],
                errors=(400, 404)),
        },
        "components": {"schemas": {"Summary": summary, "Record": record, "Connection": connection}},
    }
