-- این فایل را بکشید و داخل پنجرهٔ 3ds Max رها کنید.
(
    local folder = ""
    for source in #(getThisScriptFilename(), getSourceFileName()) where source != undefined do (
        local candidate = substituteString (getFilenamePath source) "\\" "/"
        if doesFileExist (candidate + "max_agent/ui.py") do folder = candidate
    )
    if (maxVersion())[1] < 23000 then
        messageBox "این ایجنت به 3ds Max 2021 یا جدیدتر نیاز دارد." title:"AI Agent"
    else if folder == "" then
        messageBox "اول فایل ZIP را کامل Extract کنید، بعد START_AGENT.ms را از داخل پوشهٔ بازشده بکشید." title:"AI Agent"
    else
        python.Execute ("import sys\np = r\"\"\"" + folder + "\"\"\"\nif p not in sys.path: sys.path.insert(0, p)\nimport max_agent.ui\nmax_agent.ui.show()")
)
