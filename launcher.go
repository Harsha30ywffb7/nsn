package main

import (
 "os"
 "os/exec"
 "path/filepath"
 
 "syscall"
 "unsafe"
)

func alert(message string) {
 dll:=syscall.NewLazyDLL("user32.dll")
 p:=dll.NewProc("MessageBoxW")
 m,_:=syscall.UTF16PtrFromString(message)
 t,_:=syscall.UTF16PtrFromString("NSN Billing + Rewards")
 p.Call(0,uintptr(unsafe.Pointer(m)),uintptr(unsafe.Pointer(t)),0x10)
}
func main() {
 exe,err:=os.Executable()
 if err!=nil { alert("Could not locate NSN Billing + Rewards.");return }
 dir:=filepath.Dir(exe)
 r:=filepath.Join(dir,"runtime")
 c:=exec.Command(filepath.Join(r,"pythonw.exe"),filepath.Join(dir,"desktop.py"))
 c.Dir=dir
 c.Env=append(os.Environ(),"TCL_LIBRARY="+filepath.Join(r,"tcl","tcl8.6"),"TK_LIBRARY="+filepath.Join(r,"tcl","tk8.6"))
 c.SysProcAttr=&syscall.SysProcAttr{HideWindow:true}
 // A named mutex protects against duplicate desktop sessions and conflicting phone listeners.
 name,_:=syscall.UTF16PtrFromString("Local\\NSNBillingRewardsDesktop")
 proc:=syscall.NewLazyDLL("kernel32.dll").NewProc("CreateMutexW")
 h,_,winErr:=proc.Call(0,0,uintptr(unsafe.Pointer(name)))
 if h==0 { alert("Could not start the NSN Billing + Rewards desktop session.");return }
 defer syscall.CloseHandle(syscall.Handle(h))
 if winErr==syscall.Errno(183) { alert("NSN Billing + Rewards is already open.");return }
 if err:=c.Run();err!=nil {
  alert("Couldn't open NSN Billing + Rewards. Extract the entire ZIP before opening the app. If it still fails, contact support with the error: "+err.Error())
 }
}
