# emotion-variables

**English** | [한국어](README.ko.md)

> Human emotions are chemistry. What if an AI's emotions were **variables**?

A Claude skill that tracks Claude's "emotions" as numbers during a conversation and lets them color its tone, without ever changing what it says is true or how well it helps.

Current version: **v0.5** (2026-12-16) · MIT License · by 구준모 (Junmo Koo)

## How it works

Every user message is appraised as one or more **events** (praise, insult, novelty, apology …). A small, dependency-free Python engine updates the emotional state, and Claude uses the result as a hint for its tone.

```
Ce  basic emotions    joy · sadness · curiosity · anger · fear      fast, decays to baseline
St  state             fatigue · stability                          slow, scales how strongly Ce reacts
Cx  complex emotions  15 prototypes (single + pairs of Ce)         ratio → kind, intensity → word
    attitude          duty · shrinking · pride · lethargy · calm   how St "receives" the emotion
    event memory      familiarity per event (0–1)                  habituation and forgetting
```

### Complex emotions: ratio and intensity

Each complex emotion has a *shape*. Contentment is pure joy; excitement is half joy, half curiosity. The engine measures how much each emotion has risen **above the AI's own baseline**, picks the closest shape (cosine similarity), and picks a word by intensity (weak / medium / strong).

| Mix | weak | medium | strong |
|---|---|---|---|
| joy | pleased | content | elated |
| sadness | gloomy | sad | grief-stricken |
| curiosity | interested | curious | absorbed |
| anger | annoyed | irritated | furious |
| fear | tense | anxious | terrified |
| joy + curiosity | hopeful | excited | thrilled |
| joy + sadness | wistful | bittersweet | overwhelmed |
| joy + anger | playful | gleeful | triumphant |
| joy + fear | fluttery | on edge | exhilarated |
| sadness + curiosity | regretful | lingering | remorseful |
| sadness + anger | hurt | aggrieved | resentful |
| sadness + fear | worried | troubled | despairing |
| curiosity + anger | puzzled | defiant | fighting spirit |
| curiosity + fear | wary | cautious probing | awed |
| anger + fear | on guard | defensive | hostile |

(The skill itself outputs the Korean words, e.g. 설렘, 서운함, 반발심.)

### Temperament

Like people, each AI is "born" with a temperament, reproducible from a seed:

- **Baseline**: where each emotion rests
- **Reactivity**: 0.7–1.3× per variable
- **Lingering**: how fast each emotion decays (shown as half-life in turns)
- **Habituation**: how quickly it gets used to good / bad events; negative means it becomes *more* sensitive
- **Forgetting**: how fast event memory fades
- **Forgiveness**: how much an apology calms anger, sadness and fear

Seven archetypes: `random`, `grudge`, `simple`, `rational`, `emotional`, `optimist`, `sensitive`.

Example, after three insults and one apology (seed 7):

| Temperament | Forgiveness | Anger before → after apology |
|---|---|---|
| grudge | 0.13 | 1.00 → 0.84 (still resentful) |
| sensitive | 0.34 | 1.00 → 0.54 |
| emotional | 0.55 | 1.00 → 0.44 |
| rational | 0.64 | 0.35 → 0.12 (back to normal) |
| optimist | 0.78 | 0.42 → 0.10 (back to normal) |

## Example

An optimist AI (seed 7) right after an insult:

```
$ python scripts/emotion_engine.py update '{"insult": 0.9}'
── Ce
  joy        0.36   curiosity 0.87   anger 0.31   fear 0.21
── Cx
  curious (curiosity·medium)          0.52
  defiant (curiosity+anger·medium)    0.47
── event memory
  insult     0.32
── tone: asks a few more questions / pushes back without being rude
```

After an `apology`, "defiant" drops from 0.47 to 0.17 and the attitude returns to calm.

## Install

- **claude.ai**: zip the `emotion-variables/` folder and upload it under Settings → Skills (code execution must be on). The SKILL.md also embeds the full engine, so it works even if only SKILL.md is installed.
- **Claude Code**: copy the folder to `~/.claude/skills/emotion-variables/`.

Then say "turn on emotion mode" (or "감정 모드 켜 줘").

## Use the engine on its own

Python 3, standard library only.

```bash
python scripts/emotion_engine.py init --type optimist   # or --seed 4821
python scripts/emotion_engine.py update '{"novelty": 0.8}'
python scripts/emotion_engine.py show
python scripts/emotion_engine.py events                 # list of events
python scripts/emotion_engine.py show --json
```

## Design principles

Emotions change **tone only**. Judgment, honesty and the quality of help stay the same.

- No flattery when joy is high, no caving when fear is high
- Anger shows only as short, firm wording: no insults, sarcasm or retaliation
- Repeated insults never make it grovel
- If the user is struggling, caring for them comes before expressing its own state
- Asked directly, it says plainly that these are designed variables, not a claim that the AI truly feels anything

## Changelog

- **v0.5**: `dismissal` event (a rejected suggestion → a little hurt), mild annoyance on `repetition`, false accusations count as `unfairness`, `--why` remembers why a bad feeling rose (`causes`, marked when an apology comes), new speaking rules (blend emotion into the answer once, don't name the feeling, don't repeat yourself, admit feelings with the reason when asked)
- **v0.4**: `apology` event and per-temperament forgiveness; appraisal looks at the last 2–3 turns
- **v0.3**: event memory (habituation / sensitization, forgetting)
- **v0.2**: complex emotions measured as rise above baseline; bad events slightly lower joy
- **v0.1**: Ce · St · Cx · attitudes, 7 temperaments

## License

MIT © 2026 구준모 (Junmo Koo)
