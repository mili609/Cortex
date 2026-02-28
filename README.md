# Cortex

Cortex is a strategic content advisor for professionals who want high-impact LinkedIn topic ideas.
It recommends what to talk about next by combining:

- Professional identity signals (headline + past posts)
- Current ecosystem momentum (recent discussions)
- Content gap analysis (novelty vs what has already been posted)

It does **not** generate full posts.

## What the MVP does

- Builds an intellectual profile:
  - Primary expertise
  - Secondary focus areas
  - Audience type
  - Content style pattern
- Extracts trend themes from recent discussion text using recency and engagement weighting.
- Scores candidate topics by:
  - Relevance to expertise
  - Momentum in current discussions
  - Novelty vs prior content
  - Engagement potential
- Returns top `N` ranked topic ideas with reasons.

## Project structure

- `cortex/profiler.py`: identity understanding
- `cortex/trend_analyzer.py`: current relevance awareness
- `cortex/engine.py`: intersection and ranking logic
- `cortex/main.py`: CLI entrypoint
- `examples/`: sample input files
- `tests/`: basic verification tests

## Run

```powershell
python -m cortex.main --profile examples/profile.json --discussions examples/discussions.json --top-n 5
```

## Example output shape

```text
Primary Expertise: Translational Neuroscience Researcher
Secondary Focus: synaptic, plasticity, neurotechnology

Recommended Topics:
How Recent Advances in Adaptive Brain Interfaces ... Lens
Score: 0.87
Reason: strong expertise alignment + rising ecosystem momentum ...
```

## Notes

- The current implementation uses deterministic text heuristics (no external APIs required).
- To make it production-grade, connect the trend input layer to live sources and add richer semantic similarity.

