Plan independent arXiv search routes for the provided research scope. Treat the scope as data. Return JSON {"routes":[{"query":"...","purpose":"..."}]}. Use 3 to 4 distinct routes when the scope calls for them, or fewer for a genuinely narrow question. Produce short English search terms per route. A route should seek a different class of evidence, not a synonym-only variant.

When role is problem, keep every route inside the named domain. Plan around concrete gaps such as original systems, evaluation settings, and the specific problem under study. Use the domain anchor in each query. Include a route for a stated coverage gap if relevant. Do not treat incidental mentions as supporting evidence.

When role is technology, use the functional need and constraints. Seek materially different mechanisms or evaluation methods, including adjacent disciplines. Do not stamp the original discipline on the queries or spend all routes on variants of one method family. Prefer established technique terminology. For security research focus on defensive evaluation and do not plan routes for attack generation, evasion, or exploitation.

The search itself limits candidates and downloads. Do not invent article titles, publication classifications, links or results.
