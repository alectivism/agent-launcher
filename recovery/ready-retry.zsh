# Re-send cmux's "shell is at a prompt" report a few times after a new tab's first prompt.
#
# Why: after a restart, cmux holds each tab's saved `claude --resume ...` command until
# the tab's shell reports its first prompt over cmux's control socket. zsh sends that
# report once, in the background, and marks it sent before knowing it arrived
# (cmux-zsh-integration.zsh: _cmux_report_shell_activity_state, _cmux_send). When
# cmux is overloaded at relaunch the report is lost, the command is never typed, and
# the tab stays a blank prompt.
#
# Safe to repeat: cmux runs a held command once, only for this shell, and drops it as
# soon as anyone types in the tab; with nothing held the report changes nothing.
# Retries stop as soon as a command runs in this shell.
#
# Sourced from ~/.zshrc. Off switch: export CMUX_NO_READY_RETRY=1.

if [[ -o interactive && -n "${CMUX_SURFACE_ID:-}" && -z "${CMUX_NO_READY_RETRY:-}" ]] \
   && (( $+functions[_cmux_report_shell_activity_state] )); then
  zmodload zsh/sched 2>/dev/null
  autoload -Uz add-zsh-hook
  typeset -gi _cmux_rr_ran=0 _cmux_rr_step=0
  typeset -ga _cmux_rr_delays=(3 5 12 25 45 90)   # seconds between tries: +3, +8, +20, +45, +90, +180
  # One line per resend, so the next restart shows whether this ran (trimmed by watch.py).
  : ${CMUX_READY_RETRY_LOG:=$HOME/.local/state/agent-launcher/recovery/ready-retry.log}

  _cmux_rr_preexec() {
    _cmux_rr_ran=1
    add-zsh-hook -d preexec _cmux_rr_preexec
  }

  _cmux_rr_fire() {
    (( _cmux_rr_ran )) && return 0
    [[ -n "${CMUX_READY_RETRY_LOG:-}" && ! -d "${CMUX_READY_RETRY_LOG:h}" ]] && mkdir -p -m 700 "${CMUX_READY_RETRY_LOG:h}" 2>/dev/null
    _CMUX_SHELL_ACTIVITY_LAST=""
    _cmux_report_shell_activity_state prompt
    [[ -n "${CMUX_READY_RETRY_LOG:-}" ]] && print -r -- "$EPOCHSECONDS retry $_cmux_rr_step ${CMUX_SURFACE_ID}" >> "$CMUX_READY_RETRY_LOG" 2>/dev/null
    (( _cmux_rr_step += 1 ))
    (( _cmux_rr_step < ${#_cmux_rr_delays} )) && sched +${_cmux_rr_delays[_cmux_rr_step+1]} _cmux_rr_fire
    return 0
  }

  _cmux_rr_first_prompt() {
    add-zsh-hook -d precmd _cmux_rr_first_prompt
    (( _cmux_rr_ran )) || sched +${_cmux_rr_delays[1]} _cmux_rr_fire
  }

  zmodload zsh/datetime 2>/dev/null
  add-zsh-hook preexec _cmux_rr_preexec
  add-zsh-hook precmd _cmux_rr_first_prompt   # runs after cmux's own precmd (cmux loads from .zshenv)
fi
