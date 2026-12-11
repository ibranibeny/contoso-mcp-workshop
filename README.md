# Website: MCP with GitHub Copilot and Copilot Studio

This branch publishes the learning hub at https://ibranibeny.github.io/contoso-mcp-workshop/

| Path | Page |
|---|---|
| `/` | Landing page |
| `/course/` | Interactive online course |
| `/workshop/` | Hands-on workshop |
| `/guide/` | Technical guide |

The three large pages are stored in parts under `_includes/` and joined by Jekyll when GitHub Pages builds the site. Each part is
wrapped in `raw` tags, so the HTML is published unchanged. These are generated files: don't edit them by hand.

The workshop code lives on the `main` (starter) and `solution` branches of this repository.
