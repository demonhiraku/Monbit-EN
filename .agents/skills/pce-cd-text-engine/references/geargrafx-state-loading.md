# Geargrafx MCP: savestates are bound to the build that made them

Measured 2026-11-28, Geargrafx 1.8.9. Savestate loading is not broken — it is *strict*, and the two
error strings mean different things.

## The two errors

| error | cause | fix |
|---|---|---|
| `{"error": "No media loaded"}` | `load_state_file` called with no disc/ROM loaded | `load_bios` → `load_media(.cue)` → `load_state_file(.ggs)` |
| `{"error": "Failed to load state file"}` | the state came from a **different build or region** | load the exact image the state was captured on, or cold-boot instead |

## Why: the container records the media identity

`.ggs` header = 13 B; the `content_crc` is `u32` LE at **offset 1**. The loader requires it to match the
media the process currently has loaded — the same number the MCP reports as `get_media_info().crc`.

Measured pairs:

```
_jp_title.ggs      content_crc = 1B764E84   }  load against _jp_ref.cue (crc 1B764E84) -> success
_jp_startcont.ggs  content_crc = 1B764E84   }
_en_startcont.ggs  content_crc = B4478EB1   ->  fails on _jp_ref.cue (1B764E84) and on
                                               monbit_disc.cue (2F145734): superseded build
```

So a state taken on build N will not load on build N+1, on a different region's disc, or against a
different System Card image. This is the same hazard as "a savestate carries the code of its era",
only enforced by the loader instead of merely misleading you.

## Pre-flight check (cheap, do it before spending a boot)

```
python build/ggs_state.py <state.ggs>      # prints content_crc (among other fields)
<mcp> get_media_info                        # prints the live media crc
```
Match -> the state will load. No match -> it won't; cold-boot instead. Cold boot is the stronger proof
anyway, because it cannot carry stale code.

## The first screenshot after a load can be blank

`get_screenshot()` taken immediately after `load_state_file` may return a white frame. Call
`debug_step_frame(frames=2..4)` first (it answers `pending: true` — it is async), then screenshot. A blank
frame is *not* evidence that the load failed; check `debug_get_status()` before concluding anything.

Proven end-to-end: stock card `build/vendor/stocksys/syscard3.pce` + `build/_jp_ref.cue` +
`build/_jp_title.ggs` -> JP title screen, PC `$E867`.

## Rule this earns

When a doc or an old session asserts a tool "rejects" an input, get the exact error string before writing
anything down: two different strings here had two different causes, and one session's fix ("the loader is
broken, always cold boot") was wrong in a way that cost later sessions a documented workaround.
