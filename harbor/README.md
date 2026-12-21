# Harbor control task

[Ready-to-extract task](transfer.zip) · [Task instructions](transfer/instruction.md) · [Oracle job](evidence/oracle.json) · [No-op job](evidence/nop.json)

The synthetic task grades a conditional plan for one seeker across four hiding placements. The verifier supplies the timetable, hider actions and effective deadline. It accepts data only and repeats every trajectory before awarding the fraction captured. Missing, invalid and oversized submissions receive zero. The unscored oracle script is supplied to Harbor separately from the agent image.

Tested on 21 December 2026 with Harbor 0.30.0 and Docker 29.6.1, one trial each. Oracle scored 1.0 and nop scored 0.0 with no exceptions. From the repository root with Harbor on PATH, run `bash harbor/check.sh`. It stages the current engine under tests in a temporary task directory and checks both scores. Alternatively extract the ZIP and run `harbor run -p transfer -a oracle` and `harbor run -p transfer -a nop` from the extraction directory. The unpacked source template alone requires staging.

This is a representative offline control. It uses a shared verifier container with networking disabled, not a hardened separation boundary. The full live city harness and provider calls are outside this task. A production evaluation would require a trusted independent verifier and broader task coverage.
