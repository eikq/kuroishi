Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
batPath = fso.BuildPath(baseDir, "Kuroishi.bat")
shell.Run Chr(34) & batPath & Chr(34), 0, False
