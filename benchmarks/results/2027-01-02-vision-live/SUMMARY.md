# Live vision feedback A/B (issue #7)

Task: `v01_match_reference` — make a Blender render match a reference image that is only shown as a PNG.
Model: `sensenova-6.9-flash` (anthropic protocol, think budget 8000, tier auto, temperature 0.15). Prices CNY/1M input,cache_read,output: 1,0.1,4.

| Arm | Oracle pass | Clean finish | Mean wall (s) | Mean iters | Mean tools | Images attached | Mean cost (CNY) | Tools used |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vision-on | 3/3 | 3/3 | 107.5 | 10.33 | 12.33 | 4 | 0.0900 | Bash:16, BlenderRun:4, Edit:3, Read:3, ToolLoad:3, ViewImage:4, Write:4 |
| vision-off | 3/3 | 3/3 | 149.3 | 18.67 | 20.33 | 0 | 0.1600 | Bash:26, BlenderInspect:1, BlenderRender:1, BlenderRun:7, Edit:5, ImageStats:2, Read:4, ToolLoad:3, ViewImage:3, Write:9 |

Paired outcomes over identical seeds: both pass 3, only vision-on 0, only vision-off 0, neither 0.

