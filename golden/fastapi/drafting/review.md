# Golden set A: curation sheet

For each candidate, set `decision:` to `keep` or `drop`. To fix a question or answer,
edit its `Q:` or `A:` line in place (one line each). Changed text marks the record
`edited: true` automatically. Leave the `>` evidence lines alone.

Target (60 in total): about 51 answerable plus at least 9 unanswerable that you write yourself (the last part). Keep the
section and type mix roughly proportional. Candidates per section: tutorial 34, advanced 20, root 14, deployment 10, how-to 6, reference 3, about 1, learn 1, resources 1.

Part 1 lists the paraphrased candidates **without their evidence**: rewrite each `Q:`
in your own words before you look at the source (ADR-0023 rule 2). Their evidence is
in part 3, for checking the answer afterwards. Freeze refuses a kept paraphrased
question that is still identical to the draft.

# Part 1: rewrite blind

## fa-002 · tutorial · direct · paraphrased
Q: My endpoint takes an integer id and I called it with 4.2. What comes back?
A: The same validation error as for a non-integer such as foo (Input should be a valid integer).
decision: keep

## fa-006 · tutorial · direct · paraphrased
Q: For a boolean flag passed in the URL query, which values count as turning it off?
A: 0, false, off and no, in any letter case.
decision: keep

## fa-012 · tutorial · direct · paraphrased
Q: If I add the CORS middleware without any arguments, can a browser app on another domain call my API?
A: No, its defaults are restrictive; origins, methods or headers must be explicitly enabled.
decision: keep

## fa-014 · tutorial · multi_passage · paraphrased
Q: I ask for BackgroundTasks in my endpoint and also in one of its dependencies. Do I end up with two separate queues?
A: All the background tasks are merged together and run in the background afterwards.
decision: keep

## fa-017 · tutorial · condition · paraphrased
Q: Among the 3xx redirect codes, which one is forbidden from having a response body?
A: 304 Not Modified.
decision: keep

## fa-023 · tutorial · direct · paraphrased
Q: When I mount a static files app with app.mount, what does the first string I pass control?
A: The sub-path the sub-application is mounted on; paths starting with it are handled by it.
decision: keep

## fa-028 · tutorial · multi_passage · paraphrased
Q: With a dependency that uses yield, does its cleanup code run before or after my middleware, and what about background tasks?
A: Both run after the middleware: the exit code of yield dependencies and any background tasks.
decision: keep

## fa-030 · tutorial · condition · paraphrased
Q: Can I send a JSON body with a GET request?
A: Yes, only for very complex or extreme use cases; behaviour is undefined by the specs, and Swagger UI will not show the body documentation.
decision: keep

## fa-034 · tutorial · multi_passage · paraphrased
Q: Can someone read the contents of a JWT, and what does signing it prove?
A: Not encrypted, so contents are readable; the signature proves you issued it.
decision: keep

## fa-038 · advanced · direct · paraphrased
Q: Can I plug a third-party middleware that was not written for FastAPI into my app?
A: Yes, any ASGI middleware works because FastAPI implements ASGI.
decision: keep

## fa-042 · advanced · condition · paraphrased
Q: My app sits behind a proxy and the server ignores the X-Forwarded-* headers. How do I make it honour them?
A: Start FastAPI CLI with --forwarded-allow-ips and pass the IP addresses that should be trusted; by default the server does not interpret those headers.
decision: keep

## fa-047 · advanced · direct · paraphrased
Q: A client uploads a body larger than the cap I configured. What status does the API answer with?
A: HTTP 413 Content Too Large.
decision: keep

## fa-052 · advanced · condition · paraphrased
Q: If I return a response with an unusual status code directly, will it appear in the generated API docs?
A: No, FastAPI cannot know beforehand what you will return; document them with Additional Responses.
decision: keep

## fa-053 · advanced · direct · paraphrased
Q: Should I still import WSGIMiddleware from fastapi.middleware.wsgi to embed a Flask app?
A: No, it is deprecated.
decision: keep

## fa-057 · deployment · direct · paraphrased
Q: Where do the TLS certificates for my API's domain come from?
A: A third party; the server must obtain them.
decision: keep

## fa-063 · deployment · direct · paraphrased
Q: Which company funds the FastAPI and friends open source projects as primary sponsor?
A: FastAPI Cloud.
decision: drop

## fa-065 · how-to · condition · paraphrased
Q: Is turning off /docs and /redoc in production enough to protect my API?
A: No, the path operations remain available and a flaw in your code still exists; hiding the docs is only security through obscurity.
decision: keep

## fa-067 · how-to · condition · paraphrased
Q: Why does my generated OpenAPI sometimes show two different schemas for the same Pydantic model, one for requests and one for responses?
A: In some cases, separate input and output schemas, depending on default values.
decision: keep

## fa-073 · reference · direct · paraphrased
Q: What does BackgroundTasks let you do?
A: Schedule background tasks to run after the response is sent.
decision: drop

## fa-078 · root · condition · paraphrased
Q: I cannot tell whether my function does any async work. Should I declare it with async def or plain def?
A: A normal def.
decision: keep

## fa-083 · root · direct · paraphrased
Q: I run the fastapi command without telling it which file to use. How does it locate my application object?
A: It looks for an object called app in main.py or a couple of other variants.
decision: keep

## fa-086 · root · multi_passage · paraphrased
Q: What is an environment variable, and what Python type do I get when I read one?
A: A value outside the code in the operating system; Python reads it as a str.
decision: keep

## fa-088 · root · direct · paraphrased
Q: How many interactive API docs UIs are included by default?
A: Two.
decision: drop

## fa-090 · root · direct · paraphrased
Q: How does the VS Code extension discover FastAPI apps by default?
A: By scanning the workspace for files that instantiate FastAPI().
decision: drop

# Part 2: review

## fa-001 · tutorial · direct
Q: What Python type does item_id have inside the function when it is declared as int and the request is /items/3?
A: A Python int (3), not the string "3".
> (tutorial/path-params.md) Notice that the value your function received (and returned) is `3`, as a Python `int`, not a string `"3"`.
decision: drop

## fa-003 · tutorial · condition
Q: What goes wrong if /users/{user_id} is declared before /users/me?
A: /users/{user_id} also matches /users/me, with user_id set to "me".
> (tutorial/path-params.md) Otherwise, the path for `/users/{user_id}` would match also for `/users/me`, "thinking" that it's receiving a parameter `user_id` with a value of `"me"`.
decision: keep

## fa-004 · tutorial · direct
Q: Which suffix on a path parameter makes it match a whole path including slashes?
A: `:path`, as in `{file_path:path}`.
> (tutorial/path-params.md) the last part, `:path`, tells it that the parameter should match any *path*.
decision: keep

## fa-005 · tutorial · multi_passage
Q: What URL do you use to pass /home/johndoe/myfile.txt, with the leading slash, as file_path?
A: /files//home/johndoe/myfile.txt, with a double slash between files and home.
> (tutorial/path-params.md) You might need the parameter to contain `/home/johndoe/myfile.txt`, with a leading slash (`/`).
> (tutorial/path-params.md) In that case, the URL would be: `/files//home/johndoe/myfile.txt`, with a double slash (`//`) between `files` and `home`.
decision: keep

## fa-007 · tutorial · condition
Q: What response do you get for a bool query parameter given ?short=maybe?
A: A 422 validation error.
> (tutorial/query-params.md) An empty value (`?short=`) or an unrecognized value (for example, `?short=maybe`) produces a `422` validation error.
decision: keep

## fa-008 · tutorial · direct
Q: How do you make a query parameter required?
A: Declare it without a default value.
> (tutorial/query-params.md) But when you want to make a query parameter required, you can just not declare any default value:
decision: drop

## fa-009 · tutorial · multi_passage
Q: In the example with needy, skip and limit, which query parameters are required, defaulted and optional?
A: needy is a required str, skip an int defaulting to 0, limit an optional int.
> (tutorial/query-params.md) * `needy`, a required `str`.
> (tutorial/query-params.md) * `skip`, an `int` with a default value of `0`.
> (tutorial/query-params.md) * `limit`, an optional `int`.
decision: drop

## fa-010 · tutorial · direct
Q: What three parts make up an origin?
A: Protocol, domain and port.
> (tutorial/cors.md) An origin is the combination of protocol (`http`, `https`), domain (`myapp.com`, `localhost`, `localhost.tiangolo.com`), and port (`80`, `443`, `8080`).
decision: keep

## fa-011 · tutorial · condition
Q: If allowed origins is set to the wildcard, which kinds of communication are still excluded?
A: Anything involving credentials: cookies and Authorization headers such as Bearer tokens.
> (tutorial/cors.md) It's also possible to declare the list as `"*"` (a "wildcard") to say that all are allowed.
> (tutorial/cors.md) But that will only allow certain types of communication, excluding everything that involves credentials: Cookies, Authorization headers like those used with Bearer Tokens, etc.
decision: keep

## fa-013 · tutorial · direct
Q: Which method schedules a task function on the BackgroundTasks object?
A: `.add_task()`.
> (tutorial/background-tasks.md) pass your task function to the *background tasks* object with the method `.add_task()`:
decision: drop

## fa-015 · tutorial · direct
Q: Is status_code a parameter of the path operation function or of the decorator?
A: Of the decorator method (get, post, etc.).
> (tutorial/response-status-code.md) Notice that `status_code` is a parameter of the "decorator" method (`get`, `post`, etc). Not of your *path operation function*
decision: keep

## fa-016 · tutorial · condition
Q: May a 204 response carry a body?
A: No, 204 No Content must not have a body.
> (tutorial/response-status-code.md) This response is used when there is no content to return to the client, and so the response must not have a body.
decision: drop

## fa-018 · tutorial · direct
Q: Which class do you use to return an HTTP error response to the client?
A: `HTTPException`.
> (tutorial/handling-errors.md) To return HTTP responses with errors to the client you use `HTTPException`.
decision: drop

## fa-019 · tutorial · direct
Q: Must the detail of an HTTPException be a string?
A: No, any value convertible to JSON works.
> (tutorial/handling-errors.md) you can pass any value that can be converted to JSON as the parameter `detail`, not only `str`.
decision: keep

## fa-020 · tutorial · multi_passage
Q: Why prefer UploadFile over bytes for large uploads?
A: bytes keeps the whole file in memory; UploadFile spools to disk after a size limit.
> (tutorial/request-files.md) Keep in mind that this means that the whole contents will be stored in memory. This will work well for small files.
> (tutorial/request-files.md) A file stored in memory up to a maximum size limit, and after passing this limit it will be stored on disk.
decision: keep

## fa-021 · tutorial · direct
Q: What does UploadFile.content_type hold?
A: A str with the MIME type, e.g. image/jpeg.
> (tutorial/request-files.md) `content_type`: A `str` with the content type (MIME type / media type) (e.g. `image/jpeg`).
decision: drop

## fa-022 · tutorial · direct
Q: Which package must be installed to receive uploaded files?
A: python-multipart.
> (tutorial/request-files.md) To receive uploaded files, first install [`python-multipart`](https://github.com/Kludex/python-multipart).
decision: drop

## fa-024 · tutorial · condition
Q: Does the main app's OpenAPI include routes from a mounted application?
A: No, a mounted application is independent and is not in the main app's OpenAPI or docs.
> (tutorial/static-files.md) The OpenAPI and docs from your main application won't include anything from the mounted application, etc.
decision: keep

## fa-025 · tutorial · direct
Q: What must be installed before using TestClient?
A: httpx.
> (tutorial/testing.md) To use `TestClient`, first install [`httpx`](https://www.python-httpx.org).
decision: drop

## fa-026 · tutorial · direct
Q: How must test function names start for pytest to collect them?
A: With test_.
> (tutorial/testing.md) Create functions with a name that starts with `test_` (this is a standard `pytest` convention).
decision: drop

## fa-027 · tutorial · direct
Q: Which decorator creates a middleware?
A: `@app.middleware("http")` on top of a function.
> (tutorial/middleware.md) To create a middleware you use the decorator `@app.middleware("http")` on top of a function.
decision: drop

## fa-029 · tutorial · direct
Q: What do you use to declare a request body?
A: Pydantic models.
> (tutorial/body.md) To declare a **request** body, you use [Pydantic](https://pydantic.dev/docs/) models with all their power and benefits.
decision: drop

## fa-031 · tutorial · condition
Q: When should you use the response_model decorator parameter instead of a return type annotation?
A: When you return something other than the declared type, e.g. a dict declared as a Pydantic model.
> (tutorial/response-model.md) In those cases, you can use the *path operation decorator* parameter `response_model` instead of the return type.
decision: drop

## fa-032 · tutorial · direct
Q: Which library serializes the returned data to JSON when a return type is declared?
A: Pydantic, written in Rust, so it is much faster.
> (tutorial/response-model.md) **Serialize** the returned data to JSON using Pydantic, which is written in **Rust**, so it will be **much faster**.
decision: keep

## fa-033 · tutorial · multi_passage
Q: Why is python-multipart missing after a plain `uv add fastapi`, and why does OAuth2 need it?
A: Only fastapi[standard] installs it; OAuth2 sends username and password as form data.
> (tutorial/security/first-steps.md) However, if you use the `uv add fastapi` command, the `python-multipart` package is not included by default.
> (tutorial/security/first-steps.md) This is because **OAuth2** uses "form data" for sending the `username` and `password`.
decision: drop

## fa-035 · advanced · direct
Q: Which FastAPI app parameter defines startup and shutdown logic?
A: `lifespan`, with a context manager.
> (advanced/events.md) You can define this *startup* and *shutdown* logic using the `lifespan` parameter of the `FastAPI` app, and a "context manager"
decision: keep

## fa-036 · advanced · multi_passage
Q: How many times and when does startup and shutdown code run?
A: Once each: startup before requests are received, shutdown once after possibly many requests.
> (advanced/events.md) this code will be executed **once**, **before** the application **starts receiving requests**.
> (advanced/events.md) this code will be executed **once**, **after** having handled possibly **many requests**.
decision: drop

## fa-037 · advanced · direct
Q: How do you add an ASGI middleware class with extra arguments?
A: `app.add_middleware()` takes the class first, then its arguments.
> (advanced/middleware.md) `app.add_middleware()` receives a middleware class as the first argument and any additional arguments to be passed to the middleware.
decision: keep

## fa-039 · advanced · direct
Q: Which exception do you raise instead of HTTPException inside a WebSocket endpoint?
A: `WebSocketException`.
> (advanced/websockets.md) instead we raise a `WebSocketException`.
decision: keep

## fa-040 · advanced · direct
Q: What type does a value read from an environment variable have in Python?
A: Always a str; conversion and validation are up to your code.
> (advanced/settings.md) any value read in Python from an environment variable will be a `str`, and any conversion to a different type or any validation has to be done in code.
decision: drop

## fa-041 · advanced · direct
Q: Which Pydantic class do you subclass to read settings?
A: `BaseSettings`.
> (advanced/settings.md) Import `BaseSettings` from Pydantic and create a sub-class
decision: drop

## fa-043 · advanced · direct
Q: What does --forwarded-allow-ips="*" do?
A: Trusts all incoming IPs.
> (advanced/behind-a-proxy.md) If you set it to `--forwarded-allow-ips="*"` it would trust all the incoming IPs.
decision: drop

## fa-044 · advanced · condition
Q: If I want maximum performance for responses, should I declare a response_class or a response model?
A: Use a response model and do not declare a response_class in the path operation decorator.
> (advanced/custom-response.md) if you want the maximum performance, use a [Response Model](../tutorial/response-model.md) and don't declare a `response_class` in the *path operation decorator*.
decision: keep

## fa-045 · advanced · multi_passage
Q: How is returned data serialized with and without a response model?
A: With one, Pydantic serializes to JSON; without, jsonable_encoder puts it in a JSONResponse.
> (advanced/custom-response.md) If you declare a [Response Model](../tutorial/response-model.md) FastAPI will use it to serialize the data to JSON, using Pydantic.
> (advanced/custom-response.md) If you don't declare a response model, FastAPI will use the `jsonable_encoder` explained in [JSON Compatible Encoder](../tutorial/encoder.md) and put it in a `JSONResponse`.
decision: keep

## fa-046 · advanced · direct
Q: Where do you set the maximum request body size?
A: With `max_body_size` in bytes on the app (or router or path operation).
> (advanced/request-body-limits.md) You can set `max_body_size` in bytes when you create your `FastAPI` app.
decision: drop

## fa-048 · advanced · condition
Q: What limit applies if max_body_size is left at its default None?
A: It inherits the limit of the containing router or app.
> (advanced/request-body-limits.md) If you leave `max_body_size` at its default of `None`, it inherits the limit from the router or app that contains it.
decision: drop

## fa-049 · advanced · direct
Q: Does StreamingResponse convert chunks to JSON?
A: No, chunks are passed as is.
> (advanced/stream-data.md) FastAPI will give each chunk of data to the `StreamingResponse` as is, it won't try to convert it to JSON or anything similar.
decision: keep

## fa-050 · advanced · multi_passage
Q: How do you override a dependency in tests?
A: Put the original as the key and the override as the value in app.dependency_overrides.
> (advanced/testing-dependencies.md) your **FastAPI** application has an attribute `app.dependency_overrides`, it is a simple `dict`.
> (advanced/testing-dependencies.md) you put as a key the original dependency (a function), and as the value, your dependency override (another function).
decision: keep

## fa-051 · advanced · condition
Q: Does a returned Response directly still get filtered by response_model?
A: No, it is returned directly; you must ensure the data is correct.
> (advanced/response-cookies.md) Keep in mind that if you return a response directly instead of using the `Response` parameter, FastAPI will return it directly.
decision: drop

## fa-054 · advanced · direct
Q: What mechanism tells a mounted sub-application its path prefix?
A: The ASGI `root_path`.
> (advanced/sub-applications.md) FastAPI will take care of communicating the mount path for the sub-application using a mechanism from the ASGI specification called a `root_path`.
decision: keep

## fa-055 · deployment · direct
Q: What is a common way to deploy FastAPI apps?
A: Build a Linux container image, normally with Docker.
> (deployment/docker.md) When deploying FastAPI applications a common approach is to build a **Linux container image**.
decision: keep

## fa-056 · deployment · multi_passage
Q: What is the difference between a container image and a container?
A: An image is the static stored files and default command; a container is the running instance.
> (deployment/docker.md) A container image is a **static** version of all the files, environment variables, and the default command/program that should be present in a container.
> (deployment/docker.md) In contrast to a "**container image**" that is the stored static contents, a "**container**" normally refers to the running instance, the thing that is being **executed**.
decision: drop

## fa-058 · deployment · direct
Q: Why does TLS not know which domain is requested when it starts?
A: Encryption happens at the TCP level before the domain is known.
> (deployment/https.md) The **HTTPS certificates** "certify" a **certain domain**, but the protocol and encryption happen at the TCP level, **before knowing** which domain is being dealt with.
decision: keep

## fa-059 · deployment · direct
Q: What is the main thing needed to run a FastAPI app on a remote server?
A: An ASGI server program such as Uvicorn.
> (deployment/manually.md) The main thing you need to run a **FastAPI** application (or any other ASGI application) in a remote server machine is an ASGI server program like **Uvicorn**
decision: keep

## fa-060 · deployment · direct
Q: Which server comes with FastAPI and which command starts it in production?
A: Uvicorn, started with `fastapi run`.
> (deployment/manually.md) When you install FastAPI, it comes with a production server, Uvicorn, and you can start it with the `fastapi run` command.
decision: drop

## fa-061 · deployment · multi_passage
Q: Which ASGI server supports HTTP/2 and Trio, and which was built for Django Channels?
A: Hypercorn supports HTTP/2 and Trio; Daphne is for Django Channels.
> (deployment/manually.md) an ASGI server compatible with HTTP/2 and Trio among other features.
> (deployment/manually.md) the ASGI server built for Django Channels.
decision: drop

## fa-062 · deployment · direct
Q: Who builds FastAPI Cloud?
A: The same author and team behind FastAPI.
> (deployment/cloud.md) **[FastAPI Cloud](https://fastapicloud.com)** is built by the same author and team behind **FastAPI**.
decision: drop

## fa-064 · deployment · direct
Q: Which component normally provides HTTPS outside the application server?
A: A TLS Termination Proxy.
> (deployment/concepts.md) We also saw that HTTPS is normally provided by a component **external** to your application server, a **TLS Termination Proxy**.
decision: drop

## fa-066 · how-to · direct
Q: Which argument passes extra Swagger UI configuration?
A: `swagger_ui_parameters`, on FastAPI() or get_swagger_ui_html().
> (how-to/configure-swagger-ui.md) pass the `swagger_ui_parameters` argument when creating the `FastAPI()` app object or to the `get_swagger_ui_html()` function.
decision: keep

## fa-068 · how-to · multi_passage
Q: Which status did failed authentication return before 0.122.0, and how can you restore it?
A: 403 Forbidden; override make_not_authenticated_error in your security classes.
> (how-to/authentication-error-status-code.md) they used the HTTP status code `403 Forbidden`.
> (how-to/authentication-error-status-code.md) you can revert to it by overriding the method `make_not_authenticated_error` in your security classes.
decision: keep

## fa-069 · how-to · direct
Q: Which GraphQL library is recommended for FastAPI?
A: Strawberry.
> (how-to/graphql.md) [**Strawberry**](https://strawberry.rocks/) is the **recommended** library
decision: keep

## fa-070 · how-to · direct
Q: Which setting is declared with default /openapi.json to control OpenAPI conditionally?
A: `openapi_url`.
> (how-to/conditional-openapi.md) Here we declare the setting `openapi_url` with the same default of `"/openapi.json"`.
decision: keep

## fa-071 · reference · direct
Q: What happens to execution when you raise one of these exceptions?
A: The rest of the execution is aborted.
> (reference/exceptions.md) When you raise an exception, as would happen with normal Python, the rest of the execution is aborted.
decision: drop

## fa-072 · reference · direct
Q: What does the fastapi.status module contain?
A: A group of named constants with integer status codes.
> (reference/status.md) It contains a group of named constants (variables) with integer status codes.
decision: keep

## fa-074 · about · direct
Q: What does the About section cover?
A: FastAPI, its design, inspiration and more.
> (about/index.md) About FastAPI, its design, inspiration and more.
decision: drop

## fa-075 · learn · direct
Q: How is the Learn section described?
A: As a book or course, the official and recommended way to learn FastAPI.
> (learn/index.md) You could consider this a **book**, a **course**, the **official** and recommended way to learn FastAPI.
decision: drop

## fa-076 · resources · direct
Q: What does the Resources section hold?
A: Additional resources, external links and more.
> (resources/index.md) Additional resources, external links, and more.
decision: drop

## fa-077 · root · direct
Q: Where can you use await?
A: Only inside functions created with async def.
> (async.md) You can only use `await` inside of functions created with `async def`.
decision: keep

## fa-079 · root · condition
Q: When should you use async def even without any await inside?
A: When the app has nothing to communicate with and wait for.
> (async.md) If your application (somehow) doesn't have to communicate with anything else and wait for it to respond, use `async def`, even if you don't need to use `await` inside.
decision: drop

## fa-080 · root · direct
Q: How does a tool's scope relate to its benchmark performance?
A: The simpler the problem a tool solves, the better its performance.
> (benchmarks.md) The simpler the problem solved by the tool, the better performance it will get.
decision: drop

## fa-081 · root · direct
Q: Which ASGI server does FastAPI CLI use internally?
A: Uvicorn.
> (fastapi-cli.md) Internally, **FastAPI CLI** uses [Uvicorn](https://uvicorn.dev), a high-performance, production-ready, ASGI server.
decision: drop

## fa-082 · root · condition
Q: Which command do you use in production instead of fastapi dev?
A: `fastapi run`.
> (fastapi-cli.md) For production you would use `fastapi run` instead of `fastapi dev`.
decision: drop

## fa-084 · root · direct
Q: Do you need to create or activate a virtual environment when using uv?
A: No, uv creates one automatically.
> (virtual-environments.md) `uv` creates a virtual environment for the project automatically. You don't need to create or activate one yourself.
decision: keep

## fa-085 · root · direct
Q: What settings do FastAPI apps commonly keep in environment variables?
A: Database URLs, email credentials and secret keys.
> (environment-variables.md) FastAPI applications commonly use environment variables for configuration such as database URLs, email credentials, and secret keys.
decision: drop

## fa-087 · root · multi_passage
Q: Which two projects were the key requirements for FastAPI's design?
A: Pydantic and Starlette.
> (history-design-future.md) After testing several alternatives, I decided that I was going to use [**Pydantic**](https://pydantic.dev/docs/) for its advantages.
> (history-design-future.md) During the development, I also contributed to [**Starlette**](https://starlette.dev/), the other key requirement.
decision: keep

## fa-089 · root · direct
Q: What official AI guidance is bundled with the FastAPI package?
A: An agent skill matching the installed version.
> (ai-development.md) FastAPI includes an official **agent skill**, bundled with the Python package, with guidance for the version installed in your project.
decision: drop

# Part 3: evidence for the paraphrased candidates (open after rewriting)

### fa-002
> (tutorial/path-params.md) The same error would appear if you provided a `float` instead of an `int`, as in:

### fa-006
> (tutorial/query-params.md) Values such as `0`, `false`, `off`, and `no` (including case variations) are converted to `False`.

### fa-012
> (tutorial/cors.md) The default parameters used by the `CORSMiddleware` implementation are restrictive by default

### fa-014
> (tutorial/background-tasks.md) you can declare a parameter of type `BackgroundTasks` at multiple levels: in a *path operation function*, in a dependency (dependable), in a sub-dependency, etc.
> (tutorial/background-tasks.md) so that all the background tasks are merged together and are run in the background afterwards

### fa-017
> (tutorial/response-status-code.md) Responses with these status codes may or may not have a body, except for `304`, "Not Modified", which must not have one.

### fa-023
> (tutorial/static-files.md) The first `"/static"` refers to the sub-path this "sub-application" will be "mounted" on.

### fa-028
> (tutorial/middleware.md) If you have dependencies with `yield`, the exit code will run *after* the middleware.
> (tutorial/middleware.md) they will run *after* all the middleware.

### fa-030
> (tutorial/body.md) Sending a body with a `GET` request has an undefined behavior in the specifications, nevertheless, it is supported by FastAPI, only for very complex/extreme use cases.

### fa-034
> (tutorial/security/oauth2-jwt.md) It is not encrypted, so, anyone could recover the information from the contents.
> (tutorial/security/oauth2-jwt.md) But it's signed. So, when you receive a token that you issued, you can verify that it was you who issued it.

### fa-038
> (advanced/middleware.md) you can use any ASGI middleware.

### fa-042
> (advanced/behind-a-proxy.md) But for security, as the server doesn't know it is behind a trusted proxy, it won't interpret those headers.
> (advanced/behind-a-proxy.md) You can start FastAPI CLI with the *CLI Option* `--forwarded-allow-ips` and pass the IP addresses that should be trusted to read those forwarded headers.

### fa-047
> (advanced/request-body-limits.md) FastAPI stops reading and returns an HTTP **413 Content Too Large** response

### fa-052
> (advanced/additional-status-codes.md) they won't be included in the OpenAPI schema (the API docs), because FastAPI doesn't have a way to know beforehand what you are going to return.

### fa-053
> (advanced/wsgi.md) Previously, it was recommended to use `WSGIMiddleware` from `fastapi.middleware.wsgi`, but it is now deprecated.

### fa-057
> (deployment/https.md) For HTTPS, **the server** needs to **have "certificates"** generated by a **third party**.

### fa-063
> (deployment/cloud.md) FastAPI Cloud is the primary sponsor and funding provider for the *FastAPI and friends* open source projects.

### fa-065
> (how-to/conditional-openapi.md) Hiding your documentation user interfaces in production *shouldn't* be the way to protect your API.

### fa-067
> (how-to/separate-openapi-schemas.md) it will even have **two JSON Schemas** in OpenAPI for the same Pydantic model, for input and output, depending on if they have **default values**.

### fa-073
> (reference/background.md) you can use it to schedule the execution of background tasks after the response is sent.

### fa-078
> (async.md) If you just don't know, use normal `def`.

### fa-083
> (fastapi-cli.md) assuming it's an object called `app` in a file `main.py` (or a couple other variants).

### fa-086
> (environment-variables.md) An **environment variable** (also known as an **env var**) is a value that lives outside of your Python code, in the operating system
> (advanced/settings.md) any value read in Python from an environment variable will be a `str`

### fa-088
> (features.md) there are multiple options, 2 included by default.

### fa-090
> (editor-support.md) By default, the extension will automatically discover FastAPI applications in your workspace by scanning for files that instantiate `FastAPI()`.

# Part 4: unanswerable questions (yours)

Plausible questions a FastAPI user might ask whose answer is NOT in corpus A
(e.g. about another framework, a feature FastAPI lacks, or a version-specific fact
the docs do not state). Leave unused slots empty.

## ua-001 · unanswerable
Q: How do I expose a gRPC service from my FastAPI app alongside the REST endpoints?

## ua-002 · unanswerable
Q: How do I add SAML single sign-on login to my FastAPI app?

## ua-003 · unanswerable
Q: Can I serve my FastAPI app over HTTP/3 with QUIC?

## ua-004 · unanswerable
Q: How do I implement multi-tenancy with a separate database schema per customer?

## ua-005 · unanswerable
Q: How do I add a circuit breaker or automatic retries when my endpoint calls a flaky downstream service?

## ua-006 · unanswerable
Q: How do I cache endpoint responses in Memcached?

## ua-007 · unanswerable
Q: How do I load test my FastAPI app with Locust?

## ua-008 · unanswerable
Q: How do I index and search documents in Elasticsearch from a FastAPI endpoint?

## ua-009 · unanswerable
Q: How do I set up user registration and password reset with the fastapi-users package?

## ua-010 · unanswerable
Q: How do I provision the infrastructure for a FastAPI deployment with Terraform?

## ua-011 · unanswerable
Q: 

## ua-012 · unanswerable
Q: 
