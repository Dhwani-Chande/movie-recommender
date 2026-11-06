# Milestone 2: Model and Infrastructure Quality

CS 544 Machine Learning in Production, UIC, Fall 2026. Team 4.

**Due Wednesday 25 November 2026, 11:59 PM.** 100 points, plus up to 11 bonus points.

This milestone moves you from a working model to a system that can be operated: containerized and
deployed, retrained automatically, tested, checked for data quality, and evaluated on production data
rather than a held-out split.

## Learning goals

* Deploy a model inference service with containers
* Automate retraining and deployment of models
* Test all components of the learning infrastructure
* Build an infrastructure to assess model and data quality
* Build an infrastructure to evaluate a model in production
* Use continuous integration to test infrastructure and models

## Tasks

**Containerization and deployment.** Containerize your model inference service with Docker and deploy
it to serve recommendations on port 8082 of `131.193.32.34`. In addition, run your inference service
on a separate machine while routing requests to it from your VM, and provide evidence that you tried
this, such as a screenshot or a log. You do not need to keep running it that way, only establish it
as an option.

**Cold start.** New this milestone. Users arrive with no rating history, and the stream gives you
nothing to recommend from until they rate something. Build a solution that takes a new user's self
description and derives something usable from it, for example mapping it to genres or preferences,
and use that to rank recommendations until real ratings exist. An LLM is a reasonable way to do the
mapping and you already have a working client and key from Homework 3. Keep it small; it has to run
inside your service, not as a manual step.

**Pipeline implementation, testing, and data quality.** If you have not already, migrate your
learning infrastructure into a form that is easy to maintain and test. That usually means moving out
of notebooks and splitting the pipeline steps into modules that can be called independently. Test all
steps of your pipeline so you have reasonable confidence in the correctness and robustness of your
solution, including the cold-start solution, and test the correctness of your prediction service.
Then design, implement and test a strategy for data quality problems, in particular schema
enforcement and detection of substantial drift.

**Continuous integration.** Automate your infrastructure tests on a continuous integration platform.
It should build and test the pipeline and the prediction service on every push, and produce reports
for test results and coverage. You may trigger model training from CI but are not required to.

**Automate model updates.** Set up an automated process that trains a new version of your model on
more recent data and deploys it into production, triggerable with a shell script. Provide evidence
that this mechanism deploys an updated model to your running service.

**Online model evaluation.** Evaluate the accuracy of your recommendation model in production. In
contrast to the offline evaluation in Milestone 1, design and implement a strategy to evaluate
accuracy online on production data: choose and justify a metric, and collect the telemetry it needs.
Reflect on whether the online measure agrees with what your offline evaluation predicted.

**Cost evaluation.** Measure the runtime cost of your system. The movie metadata in our deployment
carries no per-view licensing fee, so cost here means the serving cost of your own infrastructure,
for example CPU or wall-clock time per request against a rate you state, plus the token spend of any
LLM you use, converted to dollars at your provider's published rate.

**Good commits and code review.** From this point we require that you use Git for all code and
changes, with reasonably cohesive commits and appropriate commit messages. We recommend a process
where changes are integrated through pull requests reviewed within your team.

## Technical details

**Data sources.** Your Kafka topic is `movielog4`, reached through the tunnel you have been using:

```
ssh -o ServerAliveInterval=60 -L 9092:localhost:9092 <NetID>@cs544-f26.cs.uic.edu -NTf
```

The user and movie metadata API is bound to localhost on the course server in the same way:

```
ssh -o ServerAliveInterval=60 -L 8085:localhost:8085 <NetID>@cs544-f26.cs.uic.edu -NTf
curl http://localhost:8085/user/1
curl http://localhost:8085/movie/the+matrix+1999
```

`/user/<id>` returns age, occupation and gender. `/movie/<id>` returns title, genres, budget, revenue,
runtime, vote_average, release_date and the TMDB and IMDB ids. Movie ids are the strings from the
stream, so `the+matrix+1999`.

**Containerization.** We recommend Docker. It is not preinstalled, so install Docker Engine and the
compose plugin on your VM yourself; you have sudo, and the standard Docker apt repository works on
Ubuntu 24.04. Once it is in, run `sudo usermod -aG docker $USER` and log back in, which saves
prefixing every command with sudo.
You can package the model inside the container or have the container load it from an external
resource such as a mounted filesystem. Your deployment must integrate the cold-start solution, so
the self descriptions of new users are analyzed automatically as they arrive rather than by hand. The
training pipeline does not need to be containerized.

**Automating model updates.** Explore strategies for switching models without downtime, though
implementations with a short interruption while a new model is swapped in are also accepted.

**Online evaluation.** A wide range of metrics is acceptable, including proxies that give only partial
insight. Make a judgement about what is appropriate and feasible. The online metric does not need to
match your offline metric from Milestone 1 and often cannot. A fixed snapshot of production data is
sufficient here, as the focus is on establishing the measures; continuous monitoring starts in
Milestone 3. Note that the simulator writes each recommendation request back into your own topic with
the response and the latency, so `movielog4` is also your telemetry source.

**The pipeline** means all parts of the learning process: gathering training and evaluation data from
the stream and the APIs, cleaning it, extracting features, training, evaluating, serializing, serving,
and collecting telemetry. Every step should be reasonably robust and repeatable. Intermediate results
may live in files or databases on your VM. The implementation should make it easy to rerun the
pipeline after changing hyperparameters or on more recent data.

**Testing.** Test all steps of the learning and evaluation pipeline, especially data transformation
code. You do not need to test whether the machine-learning algorithm itself is correctly implemented.
Small amounts of sample data are usually sufficient and appropriate rather than full production
datasets. You likely also want to test the inference service. Use automated unit tests and report
coverage; `unittest` or `pytest` with `coverage.py` or `pytest-cov` are all fine. Testing is easier
when code is written to be testable, so consider refactoring, for example extracting the code that
parses a line from Kafka or the API into its own function, and consider mocks or stubs for parts that
rely on network connections or production files. Decide for yourselves how much testing is enough to
have confidence in correctness and robustness.

**Continuous integration.** We recommend a self-hosted GitHub Actions runner on your VM or Jenkins
installed on it. Outbound access from the VMs to GitHub has been verified, so a self-hosted runner
works. The service should run the infrastructure unit tests every time code is pushed. We do not
expect you to automate training and evaluation pipelines in CI; focus on infrastructure quality tests.

**Data quality.** Focus on schema issues and strong drift across all data sources. During and after
this assignment we may inject data quality issues into the Kafka stream or the metadata API, or make
invalid requests to your API. Make your service robust enough that it keeps working despite such
problems, or that you notice them quickly.

No cloud credits are provided this term, so the separate machine for the deployment task can be any
second machine your team has access to.

You do not need to build a visual frontend for this milestone.

## Deliverables

Push your code and include an `m2_report.md` file in the root of this repository. Submit the URL of
your latest commit to Canvas and schedule a debriefing meeting with your mentor.

The report should include these sections:

* **Containerization and deployment** (0.5 pages / 250 words max): how you containerized and deployed
  the inference service, how new users' self descriptions are analyzed in production, a pointer to the
  Dockerfile(s) and relevant implementation, and evidence that requests can be served from your
  container on a different machine.
* **Automated model updates** (0.5 pages / 250 words max): how you retrain and deploy updated models
  automatically, with a pointer to the implementation.
* **Online evaluation** (1 page / 500 words max, not counting figures): the accuracy and cost metrics
  used, the telemetry collected, and the operationalization of each metric. Comment on whether the
  online accuracy results are consistent with your Milestone 1 offline evaluation. Include or link
  results, and point to the implementation.
* **Data quality** (0.5 pages / 250 words max): the steps you took, with a pointer to the
  implementation. The checks cover at least some schema issues and some possible drift.
* **Pipeline implementation and testing** (1 page / 500 words max, not counting figures): how the
  pipeline is structured and how you tested it. Include or link a coverage report, argue why the
  testing is adequate, and point to the implementation and test suite.
* **Continuous integration** (0.5 pages / 250 words max): your CI setup for infrastructure testing,
  with a pointer to the service. Give your mentor access or share credentials privately if needed.
* **Pull requests** (optional): a short description of your review process and links to three of your
  own pull requests.
* **Team contract update**: the revised contract and the reason for the change, or the statement "no
  update to team contract".

Direct GitHub links are preferred for every pointer.

## Grading

This milestone is worth 100 points. The three bonus rows are extra, on top of the 100.

* [ ] 10pt: Most commits (>80%) are reasonably cohesive and contain reasonable commit messages. The
      code is generally reasonably well structured and understandable.
* [ ] 10pt: The report describes how the pipeline is implemented and structured and contains a pointer
      to the implementation. The implementation matches the description.
* [ ] 10pt: The inference service is containerized and deployed, serving recommendations in production,
      and considers the self-description of new users for the cold-start problem. The report describes
      the containerization and deployment with a pointer to the Dockerfile(s) and relevant
      implementation. Evidence is provided that recommendations can be routed to the container running
      on a different machine. The description matches the implementation.
* [ ] 10pt: A script retrains models on more recent data and deploys into production. The report
      describes the process, points to the implementation, and demonstrates that an updated model can
      be deployed to the running service. The description matches the implementation.
* [ ] 10pt: Data quality checks are described in the report and implemented, with a link. The checks
      cover all interfaces to external data, including the Kafka stream, the user and movie APIs, and
      your recommendation API. The description matches the implementation. At a minimum, schema
      violations in inputs are detected and handled and strong data drift is detected.
* [ ] 5pt: A suitable strategy for online model evaluation in the usual three steps: the accuracy
      metric used, the telemetry collected, and how the metric is computed from the data. A link to a
      matching implementation is provided. Results computed with that process are included or linked.
      The report comments on consistency with the Milestone 1 offline evaluation.
* [ ] 5pt: A suitable strategy for online cost evaluation in the same three steps, covering your own
      serving cost and the token spend of any LLM you use. A link to a matching implementation is
      provided, and results are included or linked.
* [ ] 10pt: Testing of the pipeline is described with a link to the tests, an argument for why the
      testing was adequate, and a coverage report included or linked.
* [ ] 10pt: The infrastructure tests are automated in a continuous integration service and triggered
      automatically when code is changed on GitHub. A pointer to the service is provided.
* [ ] 10pt: An updated team contract is provided with a reason for the change, or a statement that it
      remains unchanged.
* [ ] 10pt (individually): The team schedules a debriefing meeting within one week of submission. Team
      members can convince the mentor that they understand their solution and have thought about
      alternatives, such as different online metrics or data quality checks, and talk about their
      teamwork experience and any problems faced.
* [ ] 5pt bonus: Pull requests with real code review for the majority of changes, with a brief
      description of the process.
* [ ] 3pt bonus: Social activity.
* [ ] 3pt bonus: Going beyond the comfort zone.

If something in the shared infrastructure looks broken rather than something you have done, message
the TA rather than working around it.
