# Contributing

Open an issue with a small reproducer and the expected/actual result. Do not paste credentials, private logs, or personal project paths.

Keep the runner dependency-free and portable. Add an assertion that reproduces the reported issue, then run `python3 -m unittest discover -s tests -v`. Do not weaken security boundaries or make a manual check look automatically verified. Changes to the skill should be concise and supported by an observable workflow or test.
