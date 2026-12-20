#!/bin/sh
# Keep Playwright's profile and background arguments, but open its connection
# page in a separate Chrome window. Do not log the arguments (extension token).
exec "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --new-window "$@"
