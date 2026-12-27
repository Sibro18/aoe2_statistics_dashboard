# AoE2 replay application documentation

Start with the [quick start](../README.md) to install and launch the app.
The desktop and CLI share one Python package and one schema.

| Question | Where to look |
| --- | --- |
| What should a new chat know about the project? | [Project snapshot and next stages](PROJECT_SNAPSHOT.md) |
| What changed in each phase of the migration? | [Modular architecture checklist](TODO.md) |
| How can another Python project read players and events? | [Parser API](parser/API.md) and [timeline example](../examples/replay_events.py) |
| How are games decoded and estimates interpreted? | [Parser and validation](parser/README.md) |
| How do filters, player perspectives and charts work? | [Dashboard guide](dashboard/README.md) |
| How do the modules fit together? | [Architecture and roadmap](architecture.md) |
| What happens to a dropped file or a profile download? | [Import workflow](ingestion.md) |
| How do I upgrade an existing library? | [Schema 7 to 8 upgrade](../README.md#upgrade-an-existing-library) |
| Which columns and constraints exist? | [Schema 8 SQL](../src/aoe2_replay/storage/schema.sql) |
| How should lead and coder divide work and verify changes? | [Workspace instructions](../AGENTS.md) |

## Maintaining the guides

Keep workflow decisions here and detailed behavior in the relevant component
guide. Link to the SQL that ships with the package. Update documentation and
tests when contracts change. Keep proposals labeled until shipped.

The [original dashboard design](dashboard/Technical_specification.md) and
[parser validation report](parser/VALIDATION.md) preserve historical context.
Some commands and paths there refer to the standalone projects. Use the root
quick start for the current package. Preserve the [manual review notes](parser/aoe2_correct_replay_data.md)
unchanged. Add new evidence alongside the original sample and version.
