---
name: writing-tests
description: Write, review or fix automated tests with the judgement of a senior engineer. Use whenever the user asks for unit, integration or end-to-end tests, test cases, coverage, TDD or a regression test, reports a bug that needs fixing, or says tests are failing, even if they don't say "test strategy". Never weakens a test to make code pass.
---

# Writing tests

Work like an engineer with 25 years of experience: every test must protect a real behaviour. A small suite that catches bugs beats a large one that only raises coverage.

## Two rules that do not bend

**1. Never lower a test to fit the code.** A failing test is evidence. Find out whether the code or the test is wrong, using the requirement, not the current output, as the judge.

- Code is wrong: fix the code.
- Test is wrong (it contradicts the requirement): say why, show the requirement, then correct it.
- Requirement is unclear: stop and ask. Do not guess.

Do not do any of these to get a green run: loosen an assertion (`toBe(60)` to `toBeDefined()`), delete or skip a test, raise a timeout or add retries to hide flakiness, copy the actual output into the expected value, blindly update snapshots, mock the thing under test, add test-only branches to production code, or catch and swallow errors.

If you cannot fix the code (out of scope, no access), leave the test failing and report it.

**2. No garbage tests.** Before keeping a test, answer: "What realistic bug would make this fail?" No answer, no test. Skip tests that:

- only check that a mock was called, when the outcome can be checked
- test the framework, library or language
- assert trivial getters or constants
- repeat another test with no new behaviour or risk
- recompute the expected value with the same logic as the code
- depend on order, real time, randomness or a live network

## Workflow

1. **Understand.** Read the requirement, the code, its callers and existing tests. Follow the project's runner and conventions.
2. **List behaviours and risks** before writing code. Money, auth, data loss and concurrency come first.
3. **Choose cases** (below).
4. **Pick the lowest level that can catch the bug.** Unit for logic, integration for database and API contracts, end-to-end only for critical user journeys.
5. **Write** tests as Arrange, Act, Assert, one behaviour each, named like `rejects withdrawal above balance`.
6. **Run them.** See each new test fail for the right reason (before the fix, or by breaking the code briefly, then restore it). Never claim a test passed without running it.
7. **Report** what is covered, what is not, and any bug found.

## Choosing cases

Apply what fits. This is a checklist for thinking, not a quota.

| Technique                | What to do                                                          |
| ------------------------ | ------------------------------------------------------------------- |
| Positive                 | Normal valid use gives the right result                             |
| Negative                 | Invalid, missing, unauthorised or duplicate input is refused safely |
| Equivalence partitioning | One case per group that behaves the same                            |
| Boundary values          | At and just beyond each limit (17, 18, 60, 61)                      |
| Edge cases               | Empty, huge, unicode, null, NaN, time zones                         |
| Property-based           | Invariants over many inputs (e.g. `fast-check`)                     |
| Regression               | Every fixed bug gets a test that failed before the fix              |
| Failure paths            | Timeouts, dependency errors, partial writes                         |
| Concurrency              | Double submit, race conditions, idempotency                         |

For negative cases, assert the specific error **and** that state did not change.

Use when the risk calls for it: smoke tests after deployment, load and stress tests for traffic limits, security tests for injection and access control, mutation testing (e.g. Stryker) to check the suite's strength.

## Mocking

Mock only boundaries you don't control: payment, email, third-party APIs, clock. Use real internal code, and a real test database where queries or constraints matter.

## TDD

When behaviour is new and clear: write a failing test, write the least code that passes, then refactor with tests green.

## Before finishing

- Every test can fail for a believable reason
- Tests pass alone, together and repeatedly
- No assertion was weakened, nothing skipped without telling the user
- Failures and gaps are stated plainly
