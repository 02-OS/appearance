#!/usr/bin/env bash
# Install the shared 02-OS glass base plus one chrome variant into an airootfs.
set -euo pipefail
umask 022

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  cat >&2 <<'EOF'
Usage: apply.sh [VARIANT] AIROOTFS
       apply.sh --variant VARIANT --dest AIROOTFS

Install the shared 02-OS appearance base and one variant (01, 02, or 03) into AIROOTFS.
When VARIANT is omitted, ${APPEARANCE_VARIANT:-01} is used.
EOF
}

variant="${APPEARANCE_VARIANT:-01}"
variant_set=false
dest=""
positional=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --variant)
      if [[ $# -lt 2 ]]; then
        usage
        exit 1
      fi
      variant="$2"
      variant_set=true
      shift 2
      ;;
    --variant=*)
      variant="${1#*=}"
      variant_set=true
      shift
      ;;
    --dest)
      if [[ $# -lt 2 ]]; then
        usage
        exit 1
      fi
      dest="$2"
      shift 2
      ;;
    --dest=*)
      dest="${1#*=}"
      shift
      ;;
    --)
      shift
      while [[ $# -gt 0 ]]; do
        positional+=("$1")
        shift
      done
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
    *)
      positional+=("$1")
      shift
      ;;
  esac
done

if [[ -n "${dest}" ]]; then
  if [[ ${#positional[@]} -eq 1 && "${variant_set}" == false ]]; then
    variant="${positional[0]}"
  elif [[ ${#positional[@]} -gt 0 ]]; then
    usage
    exit 1
  fi
else
  case ${#positional[@]} in
    1)
      dest="${positional[0]}"
      ;;
    2)
      if [[ "${variant_set}" == true ]]; then
        usage
        exit 1
      fi
      variant="${positional[0]}"
      dest="${positional[1]}"
      ;;
    *)
      usage
      exit 1
      ;;
  esac
fi

if [[ ! "${variant}" =~ ^(01|02|03)$ ]]; then
  echo "Appearance variant must be 01, 02, or 03." >&2
  exit 1
fi

if [[ -z "${dest}" || ! -d "${dest}" ]]; then
  usage
  exit 1
fi

dest_abs="$(cd "${dest}" && pwd)"
if [[ "${dest_abs}" == "${root}" || "${dest_abs}" == "${root}/"* ]]; then
  echo "Refusing to install into source directory: ${dest_abs}" >&2
  exit 1
fi

copy_leaf_dir() {
  local source="$1" target="$2"
  mkdir -p -- "${target}"
  cp -a --no-preserve=ownership -- "${source}/." "${target}/"
  if [[ "$(id -u)" -eq 0 ]]; then
    chown -hR 0:0 -- "${target}"
  fi
  find "${target}" -type d -exec chmod 755 -- {} +
  find "${target}" -type f -exec chmod 644 -- {} +
}

copy_data_file() {
  local source="$1" target="$2"
  if [[ "$(id -u)" -eq 0 ]]; then
    install -D -o 0 -g 0 -m 644 -- "${source}" "${target}"
  else
    install -D -m 644 -- "${source}" "${target}"
  fi
}

copy_exec_file() {
  local source="$1" target="$2"
  if [[ "$(id -u)" -eq 0 ]]; then
    install -D -o 0 -g 0 -m 755 -- "${source}" "${target}"
  else
    install -D -m 755 -- "${source}" "${target}"
  fi
}

copy_leaf_dir "${root}/base/icons/02-OS" "${dest}/usr/share/icons/02-OS"
copy_data_file "${root}/base/hicolor/02os-logo.svg" "${dest}/usr/share/icons/hicolor/scalable/apps/02os-logo.svg"
copy_data_file "${root}/base/pixmaps/02os-logo.svg" "${dest}/usr/share/pixmaps/02os-logo.svg"
for ext_dir in "${root}/base/extensions"/*; do
  [[ -d "${ext_dir}" ]] || continue
  copy_leaf_dir "${ext_dir}" "${dest}/usr/share/gnome-shell/extensions/$(basename -- "${ext_dir}")"
done
for schema_file in "${root}/base/schemas"/*; do
  [[ -f "${schema_file}" ]] || continue
  copy_data_file "${schema_file}" "${dest}/usr/share/glib-2.0/schemas/$(basename -- "${schema_file}")"
done
for kb_file in "${root}/base/keybindings"/*; do
  [[ -f "${kb_file}" ]] || continue
  copy_data_file "${kb_file}" "${dest}/usr/share/gnome-control-center/keybindings/$(basename -- "${kb_file}")"
done

copy_data_file "${root}/base/dconf/profile/user" "${dest}/etc/dconf/profile/user"
copy_data_file "${root}/base/dconf/profile/gdm" "${dest}/etc/dconf/profile/gdm"
copy_data_file "${root}/base/dconf/00-02os" "${dest}/etc/dconf/db/local.d/00-02os"
for ext_uuid in 02-shell-theme@02os 02-panel-layout@02os 02-snap-layout@02os 02-lock-screen@02os; do
  if [[ ! -d "${dest}/usr/share/gnome-shell/extensions/${ext_uuid}" ]]; then
    echo "Missing required extension after copy: ${ext_uuid}" >&2
    exit 1
  fi
  if ! grep -q "'${ext_uuid}'" "${dest}/etc/dconf/db/local.d/00-02os"; then
    sed -i -E "s|^(enabled-extensions=\[.*)\]$|\1,'${ext_uuid}']|" "${dest}/etc/dconf/db/local.d/00-02os"
  fi
done
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 -- "${dest}/etc/dconf/db/local.d/00-02os"
fi
chmod 644 -- "${dest}/etc/dconf/db/local.d/00-02os"
copy_data_file "${root}/base/dconf/gdm-00-02os-branding" "${dest}/etc/dconf/db/gdm.d/00-02os-branding"
copy_data_file "${root}/${variant}/dconf" "${dest}/etc/dconf/db/local.d/10-variant"

rm -rf -- "${dest}/usr/share/02os/appearance"
mkdir -p -- "${dest}/usr/share/02os/appearance" \
  "${dest}/usr/share/gnome-shell/theme/02os" \
  "${dest}/usr/share/gnome-shell/extensions/02-shell-theme@02os" \
  "${dest}/etc/skel/.config/gtk-3.0" \
  "${dest}/etc/skel/.config/gtk-4.0" \
  "${dest}/etc/skel/.config/gnome-shell" \
  "${dest}/etc/02os" \
  "${dest}/usr/local/bin" \
  "${dest}/usr/share/applications"

copy_data_file "${root}/base/gtk-window-controls.css" "${dest}/usr/share/02os/appearance/gtk-window-controls.css"
for preset in 01 02 03; do
  copy_data_file "${root}/base/gtk-window-controls.css" "${dest}/usr/share/02os/appearance/${preset}/gtk-window-controls.css"
  copy_data_file "${root}/${preset}/dconf" "${dest}/usr/share/02os/appearance/${preset}/dconf"
  copy_data_file "${root}/${preset}/gtk.css" "${dest}/usr/share/02os/appearance/${preset}/gtk.css"
  copy_data_file "${root}/${preset}/shell.css" "${dest}/usr/share/02os/appearance/${preset}/shell.css"
done

copy_data_file "${root}/base/gtk-window-controls.css" "${dest}/etc/skel/.config/gtk-3.0/gtk-window-controls.css"
copy_data_file "${root}/base/gtk-window-controls.css" "${dest}/etc/skel/.config/gtk-4.0/gtk-window-controls.css"

copy_data_file "${root}/${variant}/gtk.css" "${dest}/etc/skel/.config/gtk-3.0/gtk.css"
copy_data_file "${root}/${variant}/gtk.css" "${dest}/etc/skel/.config/gtk-4.0/gtk.css"

copy_data_file "${root}/${variant}/shell.css" "${dest}/usr/share/gnome-shell/theme/02os/gnome-shell.css"
copy_data_file "${root}/${variant}/shell.css" "${dest}/usr/share/gnome-shell/extensions/02-shell-theme@02os/stylesheet.css"
copy_data_file "${root}/${variant}/shell.css" "${dest}/etc/skel/.config/gnome-shell/gnome-shell.css"

copy_exec_file "${root}/app/02os-appearance" "${dest}/usr/local/bin/02os-appearance"
copy_data_file "${root}/app/02os-appearance.desktop" "${dest}/usr/share/applications/02os-appearance.desktop"
copy_exec_file "${root}/app/02os-login-media-helper" "${dest}/usr/local/libexec/02os-login-media-helper"
copy_data_file "${root}/app/xyz.o2os.LoginScreenMedia.policy" "${dest}/usr/share/polkit-1/actions/xyz.o2os.LoginScreenMedia.policy"

printf '%s\n' "${variant}" > "${dest}/etc/02os/appearance"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 -- "${dest}/etc/02os/appearance"
fi
chmod 644 -- "${dest}/etc/02os/appearance"

if command -v glib-compile-schemas >/dev/null 2>&1; then
  glib-compile-schemas --strict "${dest}/usr/share/glib-2.0/schemas"
  if [[ -f "${dest}/usr/share/glib-2.0/schemas/gschemas.compiled" ]]; then
    [[ "$(id -u)" -ne 0 ]] || chown 0:0 -- "${dest}/usr/share/glib-2.0/schemas/gschemas.compiled"
    chmod 644 -- "${dest}/usr/share/glib-2.0/schemas/gschemas.compiled"
  fi
  while IFS= read -r -d '' schema_dir; do
    glib-compile-schemas --strict "${schema_dir}"
    if [[ -f "${schema_dir}/gschemas.compiled" ]]; then
      [[ "$(id -u)" -ne 0 ]] || chown 0:0 -- "${schema_dir}/gschemas.compiled"
      chmod 644 -- "${schema_dir}/gschemas.compiled"
    fi
  done < <(find "${dest}/usr/share/gnome-shell/extensions" -type d -name schemas -print0)
fi

if command -v dconf >/dev/null 2>&1; then
  dconf compile "${dest}/etc/dconf/db/local" "${dest}/etc/dconf/db/local.d"
  dconf compile "${dest}/etc/dconf/db/gdm" "${dest}/etc/dconf/db/gdm.d"
  for db_file in "${dest}/etc/dconf/db/local" "${dest}/etc/dconf/db/gdm"; do
    [[ "$(id -u)" -ne 0 ]] || chown 0:0 -- "${db_file}"
    chmod 644 -- "${db_file}"
  done
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f "${dest}/usr/share/icons/02-OS"
  if [[ -f "${dest}/usr/share/icons/02-OS/icon-theme.cache" ]]; then
    [[ "$(id -u)" -ne 0 ]] || chown 0:0 -- "${dest}/usr/share/icons/02-OS/icon-theme.cache"
    chmod 644 -- "${dest}/usr/share/icons/02-OS/icon-theme.cache"
  fi
fi

echo "Installed appearance base + ${variant} into ${dest}"
