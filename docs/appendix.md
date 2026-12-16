# Appendix: data files, tools and conventions

This page covers the files outside the package, the separate Gradio tool, type
checking, versioning, licensing and the vocabulary used in these pages.

## `zones.json`

| Item | Value |
| --- | --- |
| Size | 1423 entries, about 253 KB |
| Format | One JSON object keyed by zone id text |
| Entry keys | `name`, `type`, `pvpType`, `tier`, `file`, `bounds` |
| `pvpType` values | `safe`, `yellow`, `red`, `black` |
| `tier` | 1 to 8 |
| `bounds` | `{"min": [x, y], "max": [x, y]}` in world units |
| Optional keys | `extent`, `center` |

A sample entry:

```json
"1000": {
  "name": "Lymhurst",
  "type": "PLAYERCITY_SAFEAREA_02",
  "pvpType": "safe",
  "tier": 1,
  "file": "1000_CTY_FR_AUTO_T1_NON",
  "bounds": {"min": [-305, -305], "max": [295, 295]}
}
```

There are 76 distinct `type` values. A `zones.js` file with comments, an
`export default` prefix or unquoted keys also loads.

## `item_names.txt`

| Item | Value |
| --- | --- |
| Lines | 12255 |
| Encoding | Text with CRLF line endings |
| Format | `<numeric id><TAB><internal item name>` |
| Ids | 1 to 12255, unique and contiguous |

Example lines:

```
1	UNIQUE_HIDEOUT
2	T3_2H_TOOL_TRACKING
```

The GUI reads this file from the folder that holds `zones.json`. A missing file
shows items as `item <id>`. Item names are display text only; no logic depends
on them.

## `Maps/`

| Item | Value |
| --- | --- |
| Files | 1290 |
| Map images | 856 `.webp` |
| Masks | 434 `_height.png` |
| Pairs | Every mask has a map; 422 maps have no mask |
| Stems | Zone ids, plus names such as `DNG-*`, `HIDEOUT-*`, `PSG-*`, `TNL-*` |

A map is `<stem>.webp`. Its mask is `<stem>_height.png`. The `file` field in
`zones.json` is not the image stem. The zone id is.

## `python-manifest.json`

A generated list of package files, each with `path`, `sha256` and `size`. It
helps check that a copy is unmodified. The code does not read it.

## `app.py`: the separate translator

`app.py` in the repository root is a small Gradio app:

- Model: `Helsinki-NLP/opus-mt-ru-en`, loaded with `transformers`.
- Device: CUDA when available, else CPU.
- Input: one text block of up to 512 tokens.
- Generation: beam search with 5 beams, `max_length=512`, early stopping.
- Output: one English text block.
- Start: `python app.py`, then open the Gradio URL.

It has no link to `ass_radar` and no test. It needs `gradio`, `torch` and
`transformers`, which are not package dependencies. Treat it as a separate tool.

## Type checking

| Tool | Config | Note |
| --- | --- | --- |
| pyright | `include = ["ass_radar"]`, `pythonVersion = "3.11"`, `reportMissingImports = false` | In `pyproject.toml` |
| mypy | `python_version = "3.11"`, `warn_unused_configs`, `ignore_missing_imports` | In `pyproject.toml` |

The package ships `py.typed`, so a consumer's type checker reads the annotations.
Run `pyright ass_radar` or `mypy ass_radar` after `pip install` of the tool.

## Versioning

| Place | Value |
| --- | --- |
| `pyproject.toml` `version` | `0.3.3` |
| `ass_radar.__version__` | `"0.3.3"` |

Change both together. The project has no automatic version step.

## Packaging metadata

| Field | Value |
| --- | --- |
| Name | `ass-radar` |
| Import name | `ass_radar` |
| Build backend | `setuptools.build_meta`, needs `setuptools>=68` and `wheel` |
| Python | `>=3.10` |
| Classifiers | 3.10, 3.11, 3.12; Beta; Developers; MIT |
| Keywords | albion, radar, photon, relay, capture |
| Package data | `include-package-data = true`, `py.typed` included |

## Licence

`pyproject.toml` says MIT. The README says the source is for local use and that
the licence metadata must be completed before a public redistribution. Do that
before you publish the package.

## `TODO.md` conventions

- One item per line, as `- [ ] ...`.
- One clear result per item, starting with the area: `GUI: ...`,
  `Auto move: ...`.
- Change `[ ]` to `[x]` only after the change is made and checked.
- The Notes section records decisions and constants that belong to no single
  item.

## Vocabulary

| Term | Meaning in this project |
| --- | --- |
| Marker | One entity on the map: a player, mob, resource, chest or object |
| Bucket | The dictionary that holds one marker kind |
| Desync | The relay can no longer translate the stream |
| Fragment | Part of one message spread over several datagrams |
| Handshake | The Diffie-Hellman exchange that sets a session key |
| Mask | A grayscale image that marks walkable and blocked ground |
| Node | A resource marker that auto move targets |
| Pre-path | The route to the next node, computed during a gather |
| Revision | A counter that rises on each accepted state change |
| Snapshot | The JSON document a consumer reads |
| Split handshake | One proxy-side key exchange per side of the relay |
| Stick | The left analogue stick value of the virtual pad |
| XOR code | The 8-byte key that hides player positions |

## Related reading

- [configuration.md](configuration.md): paths and settings.
- [maps-and-pathfinding.md](maps-and-pathfinding.md): how the map files are used.
- [mobile-core.md](mobile-core.md): the catalog schema.
