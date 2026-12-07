# Goal

Update RalphMan with funcationality to browse Ralph loop history stored in a `.ralph` folder. Each subfolder is a Ralph loop run.

There are three components to a run. The config of the run. The system prompt. And then the detailed logs in the JSON-L file.

## Acceptance criteria
- There is a side menu that allows you to navigate between goals, feeder management and logs.
- Client code is well structured, cohesive and easy to read and not all in three giant JavaScript, HTML and CSS files.
- Client code has tests, which the Ralph loop can run to verify there are no bugs. Tests are behavior-based not implementation detail based, they They should have rich DSL test harnessing.