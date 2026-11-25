# Milestone 3: Monitoring, Experimentation, Fairness and Security

CS 544 Machine Learning in Production, UIC, Fall 2026. Team 4.

**Due Friday 11 December 2026, 11:59 PM.** 100 points.

This is the last milestone of the project. You now run the
service you built in Milestone 2 as a real production system: update it without downtime, monitor it,
test a change in production, trace every recommendation back to its model and data, and check the
system for fairness, feedback loop and security problems.

Research-track teams (9, 11, 14, 16): this is not your assignment.

## Part A: Operate the service

**1. Model updates without downtime.** Use your Milestone 2 retraining script to train on newer data
and deploy the new model. Do at least 3 updates during this milestone, with at least 2 of them in the
72 hours before you submit. Switching models should cause no significant downtime. A small load balancer in
front of two model containers is enough; you do not need Kubernetes.

**2. Availability.** Keep the service answering on port 8082 for the rest of the project. We check the
Kafka stream for the 72 hours before your submission, and the service must be up at least 70% of that
time. The simulator gives up after 800 ms, so a quick, weaker recommendation is better than a slow or
missing one.

**3. Monitoring.** Monitor these four things continuously, on a dashboard:
* availability, measured from the Kafka stream and not only from your own server
* online model accuracy, the metric from Milestone 2
* cost, meaning your serving cost and LLM token spend, as in Milestone 2
* data drift

Set up at least one alert that reaches a team member. We recommend Prometheus and Grafana, the same
tools as Lab 8.

**4. One experiment in production.** Build a way to split users between two model versions (an A/B
test or a canary release) and compare them with a suitable statistical test. Use it to answer one
question: how much does your cold-start solution, using new users' self descriptions, improve
prediction quality?

**5. Provenance.** For every recommendation your service makes, you must be able to say (a) which
model version made it, (b) which version of the pipeline code trained that model, and (c) which data
it was trained on. Any tool is fine, such as DVC or MLflow, or your own logging.

**6. Incident response plan and drill.** Write a short plan, a bullet list is fine: how you notice a
problem, how the alert reaches someone who can act, who does what, how you talk to each other during
an incident, and how you recover quickly (for example, roll back the model). Then test it. Break
something in your own system on purpose and confirm that monitoring catches it, the alert reaches a
team member, and you recover.

## Part B: Fairness, feedback loops and security

For each of fairness, feedback loops and security:
* describe the process you used to find risks, with some evidence that you followed it (notes, a
  diagram, a threat model)
* name two plausible issues and say how you would mitigate each one
* pick one of the two and check it against your real telemetry, then report what you found

It is fine if your check finds no problem. A careful analysis gets full credit either way.

**7. Fairness.** Your process should cover possible harms, bias in the data and where it comes from,
protected attributes (the user API gives age, gender and occupation), and fairness goals that conflict
with each other or with other system goals. State two fairness requirements, each with a measure that
tells you whether it is met.

**8. Feedback loops.** Name two ways your recommendations could change the data you later learn from
(ratings, watch history) with a bad result. Thinking about what you assume about the world and how
your outputs feed back into your inputs is a good place to start.

**9. Security.** Make a threat model of the data flows in your system. Name two security issues, and
at least one of them must be an attack on the model, for example fake ratings that push a movie up.

**10. One mitigation.** Pick one issue from 7, 8 or 9. Implement a fix, deploy it to production, and
compare telemetry from before and after. Say what the fix traded away, for example accuracy or latency.

## Technical details

Everything from Milestone 2 stays the same: your VM, port 8082, your Kafka topic through the tunnel on
port 9092, and the user and movie API through the tunnel on port 8085. The simulator writes every
request back into your topic with your response and its latency, so the topic is your main telemetry
source.

Our movies carry no licensing fee, so cost means your own serving cost and LLM token spend only.

For Part B, a notebook in your repository that explores the telemetry is the easiest way to show your
analysis.

## Deliverables

Push your code and include an `m3_report.md` file in the root of this repository. Submit the URL of
your latest commit to Canvas.

The report has these sections. Use direct GitHub links for every pointer.

* **Model updates and availability** (0.25 pages): evidence of your updates and that they did not
  cause significant downtime.
* **Monitoring** (0.5 pages, plus a dashboard screenshot): what you monitor, how, and what alerts you
  set and why. Link the code and give the TA access to the dashboard.
* **Experiment** (1 page): how you split users, how you track each model's quality, which statistical
  test you used and why it fits, and the result with a screenshot.
* **Provenance** (1 page): how you trace a recommendation back to its model, pipeline version and
  training data, shown with one concrete past recommendation.
* **Incident response**: a link to your plan, a short description of the drill, and a log excerpt,
  alert or screenshot from it.
* **Fairness, Feedback loops, Security** (1.5 pages each): the process, the two issues and their
  mitigations, and the telemetry check of one, with links to your analysis.
* **Mitigation** (1 page): the fix, a link to the change, the before and after numbers, and the
  tradeoffs.

## Grading

* [ ] 10pt: At least 3 model updates, 2 in the 72 hours before submission, without significant
      downtime, with evidence. The service is up at least 70% of the 72 hours before submission.
* [ ] 15pt: Monitoring covers availability, online accuracy, cost and data drift, with a dashboard
      screenshot and links. At least one alert is set up and justified. The description matches the
      implementation.
* [ ] 15pt: An experimentation setup splits users between two models and uses a suitable statistical
      test. The cold-start experiment is described, it is clear what exactly was compared, and the
      result is shown. The description matches the implementation.
* [ ] 10pt: Provenance answers model version, pipeline version and training data for a
      recommendation, shown with one concrete example and links to the implementation.
* [ ] 10pt: The incident response plan covers detection, who does what, and team communication. A
      drill was run, with evidence that monitoring caught it, the alert reached someone, and the team
      recovered.
* [ ] 10pt: Fairness: the process is described, two plausible requirements are stated with a measure
      each and a mitigation each, and one is checked with telemetry.
* [ ] 10pt: Feedback loops: the process is described, two plausible loops are stated with a
      mitigation each, and one is checked with telemetry.
* [ ] 10pt: Security: the process is described, two plausible issues are stated (at least one an
      attack on the model) with a mitigation each, and one is checked with telemetry.
* [ ] 10pt: One mitigation is implemented and deployed, with a link to the change, before and after
      telemetry, and a note on tradeoffs.

If something in the shared infrastructure looks broken rather than something you have done, message
the TA rather than working around it.
