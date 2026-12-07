# Third-party notices

The Nova AgentOps source is available under the MIT license. Dependencies remain under their respective upstream licenses. The dependency locks enumerate the resolved Python and frontend packages. An Ollama runtime and model weights are not distributed with this scaffold. Model weights will require review under their own license before any future distribution.

| Direct component | Upstream project |
| --- | --- |
| FastAPI | [fastapi/fastapi](https://github.com/fastapi/fastapi) |
| HTTPX | [encode/httpx](https://github.com/encode/httpx) |
| LangGraph | [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) |
| LangSmith SDK, used to disable external tracing | [langchain-ai/langsmith-sdk](https://github.com/langchain-ai/langsmith-sdk) |
| Pydantic and Pydantic Settings | [pydantic](https://github.com/pydantic) |
| Tenacity | [jd/tenacity](https://github.com/jd/tenacity) |
| Uvicorn | [encode/uvicorn](https://github.com/encode/uvicorn) |
| Pytest | [pytest-dev/pytest](https://github.com/pytest-dev/pytest) |
| SQLite | [SQLite copyright](https://www.sqlite.org/copyright.html) |
| React and React DOM | [facebook/react](https://github.com/facebook/react) |
| TypeScript and React type declarations | [microsoft/TypeScript](https://github.com/microsoft/TypeScript), [DefinitelyTyped](https://github.com/DefinitelyTyped/DefinitelyTyped) |
| Vite | [vitejs/vite](https://github.com/vitejs/vite) |

The Docker recipe references upstream Python, Node.js, nginx and uv images. Those distributions carry their own notices.

## Nova DocIntel fixture

`fixtures/docintel_equipment.json` includes selected fictional facts and text from Nova DocIntel's fact registry. Copyright (c) 2026 Nova DocIntel contributors. The upstream MIT license is included with the fixture. [Nova DocIntel fixture license](fixtures/DOCINTEL_LICENSE.txt)
