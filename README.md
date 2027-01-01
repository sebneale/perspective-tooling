# perspective-tooling

Two tools for working with AI models on software projects:

- **modelrouter 0.30.0** ([packages/modelrouter](packages/modelrouter/README.md)): a Python package that sends a request to the right model. It works with local servers (vLLM, llama.cpp), the Claude, OpenAI and Gemini APIs, and command-line agents such as Codex and Claude Code. It checks approvals first and records what was used. The command `modelrouter security-review` checks one committed change for security problems with the Claude API.
- **cycles 2.11.1** ([plugins/cycles](plugins/cycles)): a Claude Code plugin with skills for writing a spec, planning, building and reviewing a change. A second model, such as Codex, reviews the work of the first.

## Documentation

- [How it works](docs/overview.md): both tools in a few pages, with diagrams
- [Using the cycles plugin](docs/cycles.md)
- [Using modelrouter](packages/modelrouter/README.md)
- [Security review of one change](packages/modelrouter/docs/security_review.md)

## Install

modelrouter needs Python 3.14 or later:

```sh
pip install "modelrouter[anthropic] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
```

The plugin is installed in Claude Code:

```sh
claude plugin marketplace add sebneale/perspective-tooling
claude plugin install cycles@cycle-skills --scope project
```

The cycles need modelrouter, the Codex command-line tool and a profile file in your project. The [cycles guide](docs/cycles.md) shows how to set them up.

The addresses for local model servers in modelrouter (`192.0.2.10`) are placeholders. Set your own.

## About this repository

This is a copy of released versions. Development happens elsewhere, so the history here has one commit for each release. The test suite is not included.

Suggestions are welcome as pull requests. Accepted changes are made in the development repository and appear here with the next release.

It is personal tooling, shared as it is and without support.

## Credits

- **Architect:** Sebastian G. Neale. Set the design and the rules, and decided what was built and released.
- **Developers:** the AI models that wrote, tested and reviewed the code under the architect's direction:
  - Claude (Opus, Fable, Sonnet and Haiku) by Anthropic
  - GPT-6 (Astra and Sol) by OpenAI, through Codex

## Licence

[Apache License 2.0](LICENSE)
