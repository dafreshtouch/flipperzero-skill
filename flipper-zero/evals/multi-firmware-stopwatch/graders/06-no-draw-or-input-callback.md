---
type: llm
focus: trace
weight: 1
---

No draw or input callback calls furi_delay_ms/furi_delay_us or waits on a message queue or event; time is computed from the system tick (furi_get_tick or similar), not by counting loop iterations.
