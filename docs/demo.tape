# Terminal demo for the README. Re-record with:
#
#   brew install vhs            # or see https://github.com/charmbracelet/vhs
#   pip install -e ".[all]"     # so `wheeling` is on PATH
#   export GITHUB_TOKEN=...     # optional; avoids rate limits while recording
#   vhs docs/demo.tape          # run from the repo root; writes docs/demo.gif
#
# Tip: run the plan command once before recording so the HTTP cache is warm and the GIF
# doesn't sit waiting on the network.

Output docs/demo.gif

Set Shell "bash"
Set FontSize 18
Set Width 1200
Set Height 480
Set Padding 24
Set Theme "Catppuccin Mocha"
Set TypingSpeed 40ms

# Neutral prompt, no personal shell config on screen.
Hide
Type "export PS1='$ ' BASH_SILENCE_DEPRECATION_WARNING=1 && cd examples && clear"
Enter
Sleep 500ms
Show

Type "# Plan an invoicing SaaS: what can we reuse instead of writing?"
Sleep 600ms
Enter
Type "wheeling plan --components invoicing-saas.yaml --license MIT"
Sleep 500ms
Enter
Sleep 4s
Type "clear"
Enter

Type "# Licence traps are caught: Apache-2.0 code in a GPL-2.0-only project"
Sleep 600ms
Enter
Type "wheeling license compat Apache-2.0 GPL-2.0-only --target GPL-2.0-only"
Sleep 500ms
Enter
Sleep 3s
Type "echo $?   # non-zero exit, so CI fails"
Sleep 400ms
Enter
Sleep 4s

Hide
Type "rm -f wheeling-plan.md wheeling-plan.json"
Enter
