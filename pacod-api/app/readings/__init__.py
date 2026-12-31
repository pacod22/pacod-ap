"""Readings — the agents with ``ui_kind='reading'``.

A *reading* is a small set of photographs, each taken for one of the photo slots
of a reading kind, plus the structured interpretation of them: symbols with boxes
on the photos, theme meters, a timeline. It is a different shape of turn from a
chat message — no retrieval, no tools, one multimodal LLM call — so it lives here
rather than in ``app/agent``.

What is content belongs to the agent, not to this code: the reading kinds with
their photo slots, prompts and waiting-screen texts, the themes, the persona's
texts and the look of the front end are the agent's reading spec
(``app_settings`` ``reading.spec``, ``spec.py``). The code names no kind.

Everything else is shared with the rest of the platform: profiles, auth, quotas,
usage/cost accounting, per-profile runtime config, the agent editor (template
``vision_reading_v1``) and the admin console.

Layout:
  spec.py       the agent's reading spec (pacod-reading/1): load, validate, cache
  prompts.py    the kinds' prompts by language, as rows of the admin's Prompts page
  library.py    the entries of the spec's libraries (pacod-reading-library/1): a table of their own
  contract.py   what the engine appends to a kind's prompt and checks in the answer: what lies
                where, when to turn a photo down, which library entry a thing is
  config.py     per-profile runtime config (app_settings → Redis → env)
  storage.py    where photo/audio bytes live on disk
  images.py     normalise an upload (orient, strip EXIF, downscale) + quality score
  interpret.py  build the multimodal call, parse + normalise the result
  messages.py   user-facing texts of the API: the spec's, else neutral defaults
  tts.py        speak the reading
  purge.py      erase a user's readings (account deletion)
  reaper.py     the daily retention sweep
"""
