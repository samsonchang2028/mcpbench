package openrouter

import (
	"io"
	"os"
	"strings"
	"syscall"
	"unicode/utf8"
)

// ReadKey accepts only the fixed mounted path. openat pins every ancestor and
// forbids links; the private secret directory and regular single-link key must
// belong to the unprivileged runtime identity. The /run ancestor must not be
// group- or world-writable.
func ReadKey() (string, error) {
	fd, e := syscall.Open("/", syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_NOFOLLOW, 0)
	if e != nil {
		return "", errCall
	}
	parts := strings.Split(strings.TrimPrefix(KeyPath, "/"), "/")
	for i, part := range parts {
		last := i == len(parts)-1
		flags := syscall.O_RDONLY | syscall.O_NOFOLLOW | syscall.O_NONBLOCK
		if !last {
			flags |= syscall.O_DIRECTORY
		}
		next, e := syscall.Openat(fd, part, flags, 0)
		syscall.Close(fd)
		if e != nil {
			return "", errCall
		}
		fd = next
		var st syscall.Stat_t
		if syscall.Fstat(fd, &st) != nil {
			syscall.Close(fd)
			return "", errCall
		}
		// The /run ancestor is pinned by the same descriptor walk and must not be
		// group- or world-writable, so no other identity can swap its children.
		if i < len(parts)-2 && st.Mode&0022 != 0 {
			syscall.Close(fd)
			return "", errCall
		}
		if i >= len(parts)-2 {
			// Bind-mounting the key file creates /run/secrets as root:root; only
			// block group/other write on that runtime parent. The key file itself
			// must still be 0400 owner 1000:1000.
			if !last && i == len(parts)-2 && part == "secrets" && parts[0] == "run" {
				if st.Mode&0022 != 0 {
					syscall.Close(fd)
					return "", errCall
				}
			} else {
				mode := uint32(0700)
				if last {
					mode = 0400
				}
				if st.Uid != 1000 || st.Gid != 1000 || st.Mode&07777 != mode {
					syscall.Close(fd)
					return "", errCall
				}
			}
		}
		if last && (st.Mode&syscall.S_IFMT != syscall.S_IFREG || st.Nlink != 1 || st.Size < 1 || st.Size > 4096) {
			syscall.Close(fd)
			return "", errCall
		}
	}
	f := os.NewFile(uintptr(fd), "hosted-key")
	defer f.Close()
	b, e := io.ReadAll(io.LimitReader(f, 4097))
	if e != nil || len(b) < 1 || len(b) > 4096 || !utf8.Valid(b) || strings.ContainsAny(string(b), "\r\n\x00") {
		return "", errCall
	}
	return string(b), nil
}
