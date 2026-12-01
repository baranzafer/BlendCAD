-- Max2Cycles: araç çubuğu / menü düğmesi
-- Bu dosyayı max2cycles_export.py ile AYNI klasörde tutun ve bir kez çalıştırın
-- (Scripting > Run Script). Ardından Customize > Hotkey Editor / Toolbar'da
-- "Max2Cycles" kategorisinde "Export to Blender Cycles" komutunu bulabilirsiniz.

(
	local scriptDir = getFilenamePath (getThisScriptFilename())
	local pyFile = scriptDir + "max2cycles_export.py"
	local target = (getDir #userScripts) + "\\max2cycles_export.py"
	if doesFileExist pyFile then
	(
		if doesFileExist target do deleteFile target
		copyFile pyFile target
	)
	else messageBox ("max2cycles_export.py bulunamadı:\n" + pyFile) title:"Max2Cycles"
)

macroScript Max2Cycles_Export
	category:"Max2Cycles"
	buttonText:"Max2Cycles"
	toolTip:"Export to Blender Cycles (V-Ray / Corona -> Cycles paketi)"
(
	local f = (getDir #userScripts) + "\\max2cycles_export.py"
	if doesFileExist f then python.ExecuteFile f
	else messageBox ("Dosya yok: " + f) title:"Max2Cycles"
)

messageBox "Max2Cycles kuruldu.\nCustomize > Customize User Interface > Category: Max2Cycles" title:"Max2Cycles"
