# ruff: noqa: E501  (the example messages)
"""Which hidden tools a message asks for, by what it means.

A small model rarely looks for a tool it can't see, so Zwans offers it the ones a message asks
for (pointers.py). A table of words finds only the wordings someone thought of: on 80 messages
another model wrote, 39. An embedding model turns a text into numbers that lie close together
for texts of the same meaning, so a message can be compared with each tool's own description,
whatever its words, and for any tool, an MCP server's too. nomic-embed-text, a 274 MB
download, found 71 of the same 80, in 40 ms each, and offered a tool for 3 of 32 messages that
needed none. The table of words decides when this finds none, or there's no such model.

Messages are compared with ordinary requests as well, and one closest to those needs no tool.
Nothing leaves this machine: only a model running here is asked, and only when it's installed.
"""

import asyncio
import math
from collections.abc import Awaitable, Callable, Mapping, Sequence

Embed = Callable[[list[str]], Awaitable[list[list[float]] | None]]

MODEL = "nomic-embed-text"
# How alike a message and a description must be, from 0 to 1. Below it, the nearest tool is
# just the least unlike.
ALIKE = 0.6
MOST = 2  # tools offered for a message
SECONDS = 3.0  # the longest a turn waits; loading the model takes about one
MAX_CHARS = 2000  # of a message: what it asks for is said early on
# What most messages ask of a coding agent, which the everyday tools do.
ORDINARY = (
    "Fix the bug in the login handler, it throws an error for wrong passwords.",
    "This function returns the wrong total for some inputs. Can you take a look?",
    "Add a function that validates the user's input to utils.js.",
    "Implement caching in the service so it is faster.",
    "Add an option to the settings screen and save it.",
    "Refactor this class into smaller functions and make it more readable.",
    "Move this helper into its own module and update the code that uses it.",
    "Rename this folder and move the file into it.",
    "Explain how this file works, step by step.",
    "What does this function do, and where is it called?",
    "Write unit tests for the parser.",
    "Add an end-to-end test for signing up.",
    "Change the colour of the button and make the header stick to the top.",
    "Style this component to match the design.",
    "Make a website for my shop.",
    "Build a small web page in one HTML file that works something out.",
    "Write a resume from these notes.",
    "Improve the wording of the README.",
    "Commit these changes with a good message.",
    "Squash my last three commits into one, and revert the one before.",
    "How do I merge this branch without losing my work?",
    "Create a React component that shows a list of products.",
    "Set up a new Python project with a command line interface.",
    "Hello! What can you do?",
    "Yes, go ahead.",
    # Written by qwen2.5-coder:7b, asked for what developers type about everyday work.
    "Can you please debug the `loginHandler` function in `UserAuth.js`? It's throwing an error when handling invalid credentials.",
    "I'm encountering an issue with the `processPayment` method in `PaymentService.java`. It's failing to process payments correctly.",
    "Could you take a look at the `dataFetching` function in `DataAccess.py`? It's not returning the expected results from the database.",
    "There's a problem with the `calculateTax` function in `TaxCalculator.js`. It's returning incorrect tax amounts for certain inputs.",
    "Could you add a function to calculate the total cost in the `billing.js` file?",
    "Please insert a feature to validate user input in the `userInputHandler.js` script.",
    "I need to implement a caching mechanism in the `cacheService.js` file to improve performance.",
    "Could you write a method to fetch and display user data in the `userDataController.js` controller?",
    "Can you optimize the 'calculateTotal' method in 'OrderService.java' to improve performance?",
    "Could you simplify the logic in 'renderReport' function within 'ReportingTool.js' to make it more readable?",
    "Do you think we could extract the 'validateInput' logic from 'UserInputHandler.java' into a separate utility class?",
    "Would you recommend breaking down the 'processData' function in 'DataProcessor.py' into smaller, more focused functions?",
    "Could you please walk me through the logic in 'dataProcessor.js'?",
    "I'm having trouble understanding the implementation in 'calculateStats.py'. Could you explain it?",
    "Could you provide a detailed breakdown of how 'renderTemplate.html' works?",
    "I'm stuck on the function 'validateInput()' in 'userInputHandler.js'. Can you help me understand it?",
    "Could you write unit tests for the `calculateTax()` function in `taxCalculator.js`?",
    "Please create integration tests for the `UserRepository` class in `user.repository.ts`.",
    "Can you generate test cases for the `validateEmail()` method in `emailValidator.js`?",
    "Could you add end-to-end tests for the `login` feature in `loginFeature.e2e-spec.ts`?",
    "Could you apply the 'mainStyle.css' to the 'HomeSection' component?",
    "Please adjust the 'navbar' to have a 'transparent' background on scroll.",
    "Can you ensure the 'ProductList' uses the 'productCardStyle' for each item?",
    "Could you update the 'buttonStyle' to be 'primary' for all buttons in 'UserForm.js'?",
    "Can you please revert the changes made to `UserRegistrationService.java` in commit `abc1234`? I need to make some adjustments first.",
    "Could you help me squash the last three commits in my feature branch into a single commit? The files `DatabaseConnector.java` and `UserRepository.java` were all modified in those commits.",
    "I'm having trouble with my commit message for the merge of `develop` into `feature-x`. Could you suggest a concise and descriptive message for it?",
    "Could you please rename 'oldFunctionName' to 'newFunctionName' in the 'utilities.js' file? It's time to update it for better readability.",
    "Could you move the 'userProfile' folder to a new directory named 'userManagement' and rename it to 'userDetails'? I want to organize the project structure better.",
    "Could you rename 'oldClassName' to 'newClassName' in the 'components' folder and also move it to 'src/ui/elements' for better organization?",
    "Could you please move the 'dataHandler.js' file to 'backend/services' and rename it to 'dataProcessingService.js'? I need to reorganize the backend files.",
)


class Meaning:
    """Compares messages with what tools do. Descriptions are read once each."""

    def __init__(self, embed: Embed) -> None:
        self.embed = embed
        self._known: dict[str, list[float]] = {}
        self._reading = asyncio.Lock()

    async def prepare(self, descriptions: Sequence[str]) -> bool:
        """Read the descriptions not read yet. False when there's no model to do it."""
        async with self._reading:
            new = [
                text
                for text in dict.fromkeys([*ORDINARY, *descriptions])
                if text not in self._known
            ]
            if new:
                found = await self.embed([f"search_document: {text}" for text in new])
                if found is None or len(found) != len(new):
                    return False
                self._known |= {
                    text: _unit(vector) for text, vector in zip(new, found, strict=True)
                }
            return True

    async def asked_for(self, message: str, tools: Mapping[str, str]) -> list[str] | None:
        """The tools, given by name and description, that `message` asks for, most alike first.
        None when that can't be told: no model for it, or it took too long."""
        try:
            async with asyncio.timeout(SECONDS):
                if not await self.prepare(list(tools.values())):
                    return None
                found = await self.embed([f"search_query: {message[:MAX_CHARS]}"])
        except TimeoutError:
            return None
        if not found:
            return None
        asked = _unit(found[0])
        ordinary = max(_alike(asked, self._known[text]) for text in ORDINARY)
        near = {name: _alike(asked, self._known[text]) for name, text in tools.items()}
        best = sorted(near, key=lambda name: near[name], reverse=True)[:MOST]
        if not best or near[best[0]] < max(ALIKE, ordinary):
            return []
        return [name for name in best if near[name] >= max(ALIKE, ordinary)]


def _unit(vector: Sequence[float]) -> list[float]:
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / length for value in vector]


def _alike(one: Sequence[float], other: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(one, other, strict=True))
