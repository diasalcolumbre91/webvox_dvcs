// Webvox.exe inicia o runtime x86 que acompanha o produto.
package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func run() (int, error) {
	executable, err := os.Executable()
	if err != nil {
		return 1, err
	}
	root := filepath.Dir(executable)
	runtime := filepath.Join(root, "runtime", "pythonw.exe")
	args := []string{"-X", "utf8", filepath.Join(root, "webvox.pyz")}
	command := exec.Command(runtime, append(args, os.Args[1:]...)...)
	output, err := command.CombinedOutput()
	if failure, ok := err.(*exec.ExitError); ok {
		return failure.ExitCode(), fmt.Errorf("O Webvox encerrou com código %d.\n%s", failure.ExitCode(), output)
	}
	if err != nil {
		return 1, fmt.Errorf("Falha ao abrir o runtime do Webvox em %s.\n%s", root, err)
	}
	return 0, nil
}

func main() {
	code, err := run()
	if err != nil {
		alert := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
		message, _ := syscall.UTF16PtrFromString(err.Error())
		title, _ := syscall.UTF16PtrFromString("Webvox")
		alert.Call(0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), 0x10)
	}
	os.Exit(code)
}
