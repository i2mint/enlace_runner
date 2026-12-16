# About this build

This documentation was built on **2026-12-16 20:29 UTC** from commit a9c75e8 on branch main, for **enlace_runner 0.0.1** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.1) is behind the latest release on PyPI (0.0.2): `pip install enlace_runner` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a9c75e88a016fd87ab82f6e7e8f2ee82c234c3bf |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/enlace_runner  |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/enlace_runner                                                          |
| Run          | 49897242757                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | a9c75e88a016fd87ab82f6e7e8f2ee82c234c3bf (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #006e60                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.2, newer than the documented version (0.0.1).

## Reproduce

```bash
git clone https://github.com/i2mint/enlace_runner && cd enlace_runner
git checkout a9c75e88a016fd87ab82f6e7e8f2ee82c234c3bf
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
