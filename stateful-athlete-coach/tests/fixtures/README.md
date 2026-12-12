# B0 compatibility input

`b0-history.json` is synthetic athlete state produced by unmodified baseline
`eb16528` / source fingerprint `f3599ea5e3c38fb7d2e1965533cc8db13a99fc09640149b73c4b03887d0ae8a5`.
Run `Scenario.setup()`, then update Soul v2 with fact text
`B0 second background at identical event timestamp` and decision `legacy-change`.
All events use the fixture START timestamp. The JSON stores a SQLite backup in base64
and verbatim projection texts. One copied decision, `orphan-decision`, has no
event anchor to exercise explicit unresolved legacy behavior. No real data.
Tests restore a disposable copy and exercise Engine, preserving the input.

`b0-completed.json` is a second SQLite backup plus verbatim files from unmodified
B0 `Scenario.setup().finish()`. It includes auto-completed status and a FINAL
weekly report, but no explicit completion event. T05 must show unknown rather
than manufacture confirmation, and preserve immutable files on new appends.
