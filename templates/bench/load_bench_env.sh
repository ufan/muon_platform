#!/usr/bin/env bash
# Source this helper to export project-wise bench credentials from <workspace>/.muon/bench/credentials.env.
# Usage: source platform/templates/bench/load_bench_env.sh [workspace_root]

_muon_bench_load() {
    local ws_root="${1:-}"
    if [[ -z "${ws_root}" ]]; then
        local script_dir
        script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
        ws_root="$(cd "${script_dir}/../../.." && pwd)"
    fi

    local bench_dir="${ws_root}/.muon/bench"
    local cred_file="${bench_dir}/credentials.env"

    if [[ ! -f "${cred_file}" ]]; then
        echo "muon-bench: missing ${cred_file} (see platform/templates/bench/README.md)" >&2
        return 1
    fi

    local resolved_cred resolved_dir dir_perm target_dir_perm file_perm
    resolved_cred="$(readlink -f "${cred_file}" 2>/dev/null || echo "${cred_file}")"
    resolved_dir="$(dirname "${resolved_cred}")"

    dir_perm="$(stat -L -c '%a' "${bench_dir}" 2>/dev/null || stat -L -f '%Lp' "${bench_dir}")"
    target_dir_perm="$(stat -L -c '%a' "${resolved_dir}" 2>/dev/null || stat -L -f '%Lp' "${resolved_dir}")"
    file_perm="$(stat -L -c '%a' "${cred_file}" 2>/dev/null || stat -L -f '%Lp' "${cred_file}")"

    if (( 8#${dir_perm} & 8#077 )); then
        echo "muon-bench: refusing to load — ${bench_dir} has mode ${dir_perm}; run: chmod 700 ${bench_dir}" >&2
        return 1
    fi
    if (( 8#${target_dir_perm} & 8#077 )); then
        echo "muon-bench: refusing to load — ${resolved_dir} has mode ${target_dir_perm}; run: chmod 700 ${resolved_dir}" >&2
        return 1
    fi
    if (( 8#${file_perm} & 8#077 )); then
        echo "muon-bench: refusing to load — ${resolved_cred} has mode ${file_perm}; run: chmod 600 ${resolved_cred}" >&2
        return 1
    fi

    set -a
    # shellcheck disable=SC1090
    source "${cred_file}"
    set +a

    export MUON_BENCH_CONFIG="${bench_dir}/bench.yml"
    return 0
}

_muon_bench_load "$@"
unset -f _muon_bench_load
