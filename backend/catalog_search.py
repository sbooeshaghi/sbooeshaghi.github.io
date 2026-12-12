"""Small, deterministic lexical search. Exact identities win; prose needn't match filler words."""
import re
from urllib.parse import urlsplit

STOP = set("a an and are as at be by can could do does for from get how i if in into is it me my of on or our that the their them they to we what when where which who with would you your".split())


def ranked(database, query, kind, scope_filter, scope_args, limit, offset):
    fields = "SELECT o.id,o.kind,o.label,o.description,o.url"
    filters = (" AND o.kind=?" if kind else "") + scope_filter
    filter_args = ([kind] if kind else []) + scope_args
    identity = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", query.strip(), flags=re.I)
    orcid = re.fullmatch(r"(?:orcid:\s*|https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])/?", identity, re.I)
    if orcid:
        identity = "https://orcid.org/" + orcid[1].upper()
    if re.fullmatch(r"10\.\d{4,9}/\S+", identity) or re.fullmatch(r"[a-z_]+:[^\s]+", identity):
        # An ID is not a bag of words. A DOI belongs to a version, never to
        # everything whose prose or reference list happens to mention it.
        local = urlsplit(identity).path if re.match(r"https?://(?:www\.)?sina\.bio/", identity, re.I) else None
        source = (" FROM objects o WHERE (o.id=? OR o.id IN "
                  "(SELECT object_id FROM identifiers WHERE value=? COLLATE NOCASE)"
                  " OR (o.url=? AND o.kind NOT IN ('quote','link')))" + filters)
        args = [identity, identity, local, *filter_args]
        total = database.execute("SELECT COUNT(*)" + source, args).fetchone()[0]
        if not total and identity.startswith("10.") and identity.endswith((".", ",")):
            # Keep significant punctuation when it is part of a registered DOI.
            args[1] = identity.rstrip(".,")
            total = database.execute("SELECT COUNT(*)" + source, args).fetchone()[0]
        return database.execute(fields + source + " ORDER BY o.id LIMIT ? OFFSET ?",
                                [*args, limit, offset]).fetchall(), total, "identifier" if total else "none"
    tokens = list(dict.fromkeys(re.findall(r"\w+", query.casefold())))[:24]
    if not tokens:
        return [], 0, "none"
    keywords = [token for token in tokens if token not in STOP and len(token) > 1][:12]
    def match(terms, operator):
        return operator.join(f'"{term}"*' for term in terms)
    attempts = [(match(keywords or tokens, " AND "), False)]
    terms = list(dict.fromkeys(t[:-1] if len(t) > 4 and t.endswith("s") and
                               not t.endswith(("ss", "is", "us")) else t for t in keywords))
    if len(terms) >= 2:
        # Require two distinct terms in the inverted index, without rescanning
        # the text of every candidate document for every token.
        pairs = [f'("{t}"* AND ({match(terms[i+1:], " OR ")}))' for i,t in enumerate(terms[:-1])]
        attempts.append((" OR ".join(pairs), True))
    for expression, relaxed in attempts:
        source = " FROM search_fts JOIN objects o ON o.id=search_fts.object_id WHERE search_fts MATCH ?"
        source += filters
        args = [expression, *filter_args]
        total = database.execute("SELECT COUNT(*)" + source, args).fetchone()[0]
        if not total:
            continue
        if not relaxed and not kind and len(terms) >= 3 and total == 1 and database.execute(
                "SELECT o.kind" + source, args).fetchone()[0] == "guide":
            continue  # A whole-site guide can match words spread across unrelated tools.
        boost = "0 + 0"
        boost_args = []
        if len(terms) >= 2:
            # Prefer a focused tool or answered question covering most of the task.
            # Break ties by coverage before BM25, which favors short claim snippets.
            hits = " + ".join("(instr(lower(o.label || ' ' || o.description || ' ' || "
                              "search_fts.content),?) > 0)" for _ in terms)
            boost = ("CASE WHEN o.kind='question' OR "
                     "(o.kind='software' AND json_type(o.properties,'$.guide') IS NOT NULL) "
                     f"THEN max(0, ({hits}) - ?) ELSE 0 END")
            boost_args = [*terms, max(2, (len(terms)+1)//2)-1]
        rows = database.execute(fields + source + """ ORDER BY
            (o.id = ? OR o.label = ? COLLATE NOCASE OR EXISTS
                (SELECT 1 FROM identifiers i WHERE i.object_id=o.id AND i.value=? COLLATE NOCASE)) DESC,
            """ + boost + """ DESC,
            bm25(search_fts,0,0,5,2,1,2), o.label COLLATE NOCASE, o.id LIMIT ? OFFSET ?
            """, [*args, query, query.strip(), identity, *boost_args, limit, offset]).fetchall()
        return rows, total, "partial" if relaxed else "all_terms"
    return [], 0, "none"
