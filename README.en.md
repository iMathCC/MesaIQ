# MesaIQ

[Português](README.md) · **English**

[![CI](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/iMathCC/MesaIQ/actions/workflows/ci.yml)

MesaIQ shows what a restaurant's customers criticized most in each month, with the reviews behind each problem.

![Report, in Portuguese, of a fictional restaurant in August 2026. Customer service comes first, with 11 of 31 reviews, and got worse since July. For food, the page says that it cannot tell whether it improved. A link leads to the other criticisms, such as a cockroach on the wall. In September, customer service improved.](docs/demo-report.gif)

*The "what to fix first" report, with fictional data, in Portuguese.*

- **No AI in the report.** The numbers come from SQL queries, and each problem shows the original reviews.
- **Careful about changes.** The page only says that something got worse or better when the difference from the previous month is clear.
- **Limits.** The order is by frequency, not by severity. The criticisms are classified beforehand, by an AI that can be wrong: in the test, 6 of the 9 criticisms it found about customer service [were right](evals/REPORT.md).

In the [test of the page](evals/usability/REPORT.md), two people from outside the tech field met the criterion but got the same question wrong, and the page was fixed. After an invalid attempt, made with the wrong month, a new person got all five questions right. These are few people: it does not prove that the page is clear to everyone.

The project also imports reviews from CSV files, uses an LLM (Google Gemini) to extract the sentiment, a summary and the aspects mentioned, and [answers questions](#questions) with sources. An MCP client, such as Claude Code, can run the same queries used in the answers.

**Status:** v1.2.0. This is a portfolio project, for local use and with fictional data. The API has no authentication. The reviews, the prompts and the other documents are in Portuguese.

## Results

| What was measured | Result | Cases | Report (in Portuguese) |
| --- | --- | --- | --- |
| Analysis: correct sentiment | 86.8% (33/38) | 50 reviews; 12 are mixed and not counted here | [analysis](evals/REPORT.md) |
| Search: at least one relevant review in the top 5 | 100.0% (20/20); keyword search, 55.0% (11/20) | 20 questions over 200 reviews | [search](evals/search/REPORT.md) |
| Answers: statements supported by their sources | 95.3% (61/64) | 40 questions | [answers](evals/answers/REPORT.md) |
| Meaning check: distortions detected | 85.0% (34/40); faithful statements blocked by mistake, 0.0% (0/40) | 40 pairs of statements, one faithful and one distorted | [check](evals/support/REPORT.md) |

How to read these numbers:

- **The data is fictional and the cases are few.** AI generated the reviews and the questions. Nothing here guarantees the same results with real customers.
- **Analysis:** always answering "negative" would get 50.0% (19/38). Of the 5 errors, 3 are calls that failed with HTTP 503 from Gemini.
- **Search:** half of the questions were written without the main words of the reviews, which puts keyword search at a disadvantage by design. It got 1 of 10 of those; on the others, both searches got 10 of 10.
- **Answers:** an AI suggested the labels and I validated them, already seeing the suggestion. This favors agreement and is not the same as independent human labeling. The 95.3% was measured **without** the meaning check, which came later.
- **Meaning check:** AI wrote the pairs, and I labeled the 80 items without seeing the expected label; I agreed on 72. With 40 distortions, the 95% confidence interval for detection is 70.9% to 92.9%.

## Technical decisions

- **A small difference is not a conclusion.** The trend uses Newcombe's 95% interval for the difference between the percentages of the two months. If it includes zero, there is no clear change, and with fewer than 20 reviews in either month there is no comparison. [`trend.py`](src/mesaiq/application/services/trend.py)
- **The report is a single snapshot of the database.** Totals, comparison and reviews come from the same `REPEATABLE READ` transaction, so an import in the middle does not mix numbers. [`priority_repository.py`](src/mesaiq/infrastructure/database/repositories/priority_repository.py)
- **The LLM never holds the database.** One short transaction reserves the review, the model is called outside any transaction, and another short transaction saves the result. [`process_pending_reviews.py`](src/mesaiq/application/use_cases/process_pending_reviews.py)
- **Concurrent runs do not repeat work.** Reservations use `FOR UPDATE SKIP LOCKED`, and each attempt has an `attempt_id`. A late result, from an attempt that lost its reservation, is discarded. [`analysis_repository.py`](src/mesaiq/infrastructure/database/repositories/analysis_repository.py)
- **No answer without sources.** The model picks from four read-only queries and writes the answer. The server checks that each source was retrieved for that question and that the numbers are in it. If any check fails, the whole answer is refused. [`citation_verifier.py`](src/mesaiq/application/services/citation_verifier.py)
- **The meaning is also checked, in a separate call.** It compares each statement with the sources it cites, without receiving the question, and the server removes what they do not support. It is an opinion, not a proof: it can be wrong both ways and, by default, it comes from the same model that wrote the answer. It was only turned on after meeting a criterion written before the measurement. [`support_checker.py`](src/mesaiq/application/services/support_checker.py)
- **Search does not mix restaurants.** The restaurant filter runs in SQL, before sorting and limiting. [`embedding_repository.py`](src/mesaiq/infrastructure/database/repositories/embedding_repository.py)
- **The MCP server cannot write.** There are two independent barriers: every transaction is `READ ONLY`, and the database user only has `SELECT`. [`read_only.py`](src/mesaiq/infrastructure/database/read_only.py)

## Run the demo

You need Linux, macOS or WSL, with [uv](https://docs.astral.sh/uv/) and Docker with Docker Compose. No Gemini key is needed.

1. Set up the project and create a demo database with 215 fictional reviews. The first run downloads about 490 MB for the search model.

   ```bash
   git clone https://github.com/iMathCC/MesaIQ.git
   cd MesaIQ
   cp -n .env.example .env
   uv sync
   docker compose up -d --wait postgres
   uv run python -m evals.demo --database mesaiq_demo
   ```

2. Start the API on that database:

   ```bash
   MESAIQ_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_demo \
     uv run mesaiq
   ```

3. In another terminal, search by meaning. The question is "Does the food arrive cold?":

   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/restaurants/e98c7e23-cc37-5840-b703-93b511d1c020/reviews/search \
     -H "Content-Type: application/json" -d '{"question": "A comida chega fria?", "limit": 3}'
   ```

   The first search takes a few seconds, to load the model. The top result is a 1-star review that says the pizza arrived cold for the third time.

If port 5433 is in use, change `POSTGRES_PORT` and the port in `MESAIQ_DATABASE_URL` in `.env`, and also the port in step 2.

### Web interface

An optional page, in Portuguese, has the report and the questions in two tabs. It is off by default. With the demo database ready and the API from step 2 stopped (Ctrl+C):

```bash
MESAIQ_UI_ENABLED=true \
MESAIQ_DATABASE_URL=postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq_demo \
  uv run --extra ui mesaiq
```

Open <http://127.0.0.1:8000/app/>. The report of the first restaurant is already there, with no key needed. It opens in September; to see the one in the GIF, choose August ("agosto").

### Questions

The "Perguntar" (Ask) tab answers one question at a time and shows the sources next to the answer. It needs `MESAIQ_GEMINI_API_KEY` in `.env`, and the question and the reviews found are sent to Google.

![MesaIQ web page with three questions about a fictional restaurant, in Portuguese. About the waiters' service, four numbered statements, each linked to the review it cites. About the average rating in August 2026, 2.77, over 31 reviews. About meal vouchers, a message that there is no data.](docs/demo-ui.gif)

*Recorded in 1.1.0, with the real Gemini and fictional data; this page is now the "Perguntar" (Ask) tab. The wait for the answers was shortened.*

### MCP server

An MCP client, such as Claude Code, can run the same queries, read-only. The [MCP guide](docs/MCP.md), in Portuguese, shows how to set it up.

![Claude Code terminal with two questions to MesaIQ, in Portuguese. First, the average rating in August 2026 is 2.77, over 31 reviews. Second, asked whether the restaurant takes meal vouchers, it answers that there is no data about it.](docs/demo-mcp.png)

*Claude Code querying MesaIQ through MCP, with fictional data. Excerpts from a single conversation, in Portuguese.*

### Next steps

To go further, in Portuguese: [use it from Claude Code](docs/MCP.md) and [all API routes](docs/API.md). Analysis and answers need a Gemini key and send text to Google. On the free tier, **do not send real customer data**.

## Limitations

- There is no authentication. Do not expose the API to the internet.
- The server checks that a source exists and contains the numbers, not that it supports the statement. A separate check covers the meaning, but it is the opinion of a model, not a proof. By default it is the same model that writes the answer, so it can repeat its own mistake. It [missed 6 of 40 distortions](evals/support/REPORT.md) in the test and, in a separate measure, removed 1 of 61 correct statements. A malicious review can still distort the text. If Gemini does not respond to this check, the answer is shown with a warning.
- With MCP, the data goes to the client's model and to the company behind it, and the citation checks **do not apply** to what that model writes.
- Import, analysis and embedding generation run inside the request.
- Search always returns the closest reviews, even when none of them answers the question.

The full list is in the [roadmap](docs/ROADMAP.md#3-pendências-aceitas-na-v1), in Portuguese.

## Use of AI

AI agents have assisted with the code, tests and documentation since the start. Some commits credit Claude as co-author; those from November 2026 do not, although AI was used then too. The instructions given to the agents are in [AGENTS.md](AGENTS.md).

AI also took part in the quality evaluations:

- **Data:** it generated the reviews, the questions, the expected answers and the fixed analyses of the demo database.
- **Analysis labels:** made by me; the aspects of 27 of the 50 reviews were adjusted with help from AI.
- **Search labels:** made by me, blind; 3 of the 127 were corrected after an AI suggestion.
- **Answer labels:** suggested by an AI and validated by me.
- **Meaning check:** an AI wrote the test pairs, the expected labels and the prompt. I labeled the 80 test items without seeing the expected labels.

## License

[MIT](LICENSE).
