# How perspective-tooling works

perspective-tooling is two tools for working with AI models. One sends each request to the right model. The other runs the work around it.

| Part | What it is | What it does |
| --- | --- | --- |
| **modelrouter** | A Python package and command line tool | Sends a request to a named or chosen model, checks that the data may go there, and leaves a receipt |
| **cycles** | A plugin for Claude Code | Takes a piece of work from requirement to merge, with a separate model checking each stage |

The two are released separately. Cycles needs modelrouter: every Codex model it uses is started through the router. modelrouter also works alone, in any Python program.

## How modelrouter sends a request

The router chooses a model only when you give it a kind of job. In the other two cases, you say which model you want.

```mermaid
flowchart TD
    A["You name the model<br/>modelrouter run"] --> S
    B["You name the kind of job<br/>modelrouter tier run"] --> P["Router picks from a list:<br/>the first model that is installed,<br/>allowed and not at its limit"]
    P --> S{"Safety checks<br/>Is this kind of data approved for this destination?<br/>Does the tool still work as expected, are the limits kept?"}
    S -- no --> X["Refused, nothing is sent"]
    S -- yes --> C["Codex command line<br/>GPT-6.3 Astra, GPT-6.2 Sol"]
    S -- yes --> D["Claude command line<br/>Fable, Opus, Sonnet, Haiku"]
    S -- yes --> E["Servers and APIs<br/>your own servers, rented GPUs,<br/>OpenAI, Anthropic"]
    C --> R["Receipt: model, data class, result.<br/>Never the prompt."]
    D --> R
    E --> R
    Y["Your Python program<br/>LLM and Embedder"] --> E2["The server or API you set up,<br/>Gemini included"]
```

Calls from your own Python code go straight to the server you set up. They don't pass the approval checks.

When you name a kind of job, the router tries these models in order:

| Kind of job | First choice | Then |
| --- | --- | --- |
| Extract facts | Claude Haiku | Gemma |
| Summarise or draft | GPT Sol | Claude Sonnet, then Gemma |
| Build | GPT Astra | Claude Sonnet |
| Review | GPT Astra | Claude Fable, then Opus |
| Design | Claude Fable | GPT Astra, then Opus |

Gemma runs on your own server. The router uses it only when you allow it for that job (`--local`) and the job is plain text (`--shape text`).

When a model reaches its usage limit, the router rests it, and later jobs skip it. The job that reached the limit moves on to the next model only if it doesn't change files.

For an independent review, it skips models from the same company as the author.

## How the cycles choose a model

In the cycles, each role has a set model, so the same kind of work goes to the same one. The boxes with a thick border are the independent checks.

```mermaid
flowchart TD
    S["Supervisor: Claude Opus, or Sonnet for simple reviews<br/>plans the steps, runs the tests, judges every finding"]
    S --> P1
    S --> B1
    S --> R1
    subgraph Plan
        P1["Write the plan<br/>settled text: Sol, open design: Fable"] --> P2["Check the plan<br/>Astra"] --> P3["Correct the plan<br/>then it is checked again"]
    end
    subgraph Build
        B1["Build one part<br/>code: Astra, documents: Sol"] --> B2["Check that part<br/>code: Opus, documents: Sonnet"] --> B3["Check the whole phase<br/>if it had a risky part: Fable"]
    end
    subgraph Review["Review the pull request"]
        R1["Collect the facts<br/>Sol"] --> R2["Check the change<br/>routine code: Sol or Opus,<br/>complex or risky: Fable,<br/>only documents: see below"] --> R3["Fix what was found<br/>code: Astra, documents: Sol<br/>then it is checked again"]
    end
    classDef check stroke-width:4px
    class P2,B2,B3,R2 check
```

A pull request that changes only documents is checked by the supervisor. If you set up tracks in your profile, Sol or Sonnet reviews it as well.

Work counts as risky when a mistake would be serious or hard to undo, for example in security, data handling or shared interfaces.

## When a model isn't available

| What's missing | modelrouter | Cycles |
| --- | --- | --- |
| **Your own AI server** | Uses Claude or GPT for the jobs above. Local search and speech-to-text have no backup. | Work as normal. The server is only an optional helper. |
| **Codex** | Uses the Claude models for the jobs above, but can't give Claude's own work an independent review. | Don't start, except the documentation check (`cycle-docs`). They need a model from a second company to check Claude's work. |

Expect lower quality from a backup. If you name the model yourself, the router doesn't switch to another one.

## What keeps it safe

- **The author never reviews its own work.** A separate model or a fresh session does it.
- **People keep the big decisions.** Releases and paid test calls need a person's approval.
- **There are limits on retries.** After a set number of attempts, the work stops and asks.
- **Progress is saved.** Long work can continue after an interruption, and the reviews are kept with the code.
