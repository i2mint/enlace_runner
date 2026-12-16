# About this build

This documentation was built on **2026-12-16 20:22 UTC** from commit b291edb on branch main, for **enlace_runner 0.0.1** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b291edbf90c8455c5a1b3c81ebdb91c63477772d |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/enlace_runner  |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/enlace_runner                                                          |
| Run          | 49895821047                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b291edbf90c8455c5a1b3c81ebdb91c63477772d (in the history of the built commit) |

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

enlace_runner is not on PyPI.

## Reproduce

```bash
git clone https://github.com/i2mint/enlace_runner && cd enlace_runner
git checkout b291edbf90c8455c5a1b3c81ebdb91c63477772d
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
