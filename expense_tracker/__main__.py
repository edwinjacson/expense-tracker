"""Lets you run the tool with `python -m expense_tracker`."""  # docstring explaining the usage

from expense_tracker.cli import main  # import the entry-point function from the CLI module

raise SystemExit(main())  # run main(), then exit the process with the code it returned (0 for success)
