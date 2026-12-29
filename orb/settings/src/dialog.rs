//! Native pickers. Do not add model paths to the Windows recent-documents list.
use windows::{
    core::{w, Result, HSTRING},
    Win32::{
        System::Com::{
            CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_INPROC_SERVER,
            COINIT_APARTMENTTHREADED,
        },
        UI::{Input::KeyboardAndMouse::GetActiveWindow, Shell::*},
    },
};

pub fn browse(folder: &str, extension: &str) -> Option<String> {
    unsafe {
        let initialized = CoInitializeEx(None, COINIT_APARTMENTTHREADED).is_ok();
        let result = pick(folder, extension);
        if initialized {
            CoUninitialize();
        }
        result.ok()
    }
}

unsafe fn pick(folder: &str, extension: &str) -> Result<String> {
    let dialog: IFileOpenDialog = CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)?;
    let mut flags =
        dialog.GetOptions()? | FOS_DONTADDTORECENT | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST;
    if extension.is_empty() {
        flags |= FOS_PICKFOLDERS;
        dialog.SetTitle(w!("选择模型目录"))?;
    } else {
        flags |= FOS_FILEMUSTEXIST;
        let pattern = if extension == "gguf" {
            w!("*.gguf")
        } else {
            w!("*.onnx")
        };
        dialog.SetFileTypes(&[Common::COMDLG_FILTERSPEC {
            pszName: w!("模型文件"),
            pszSpec: pattern,
        }])?;
        dialog.SetTitle(w!("选择模型文件"))?;
    }
    dialog.SetOptions(flags)?;
    if let Ok(dir) = SHCreateItemFromParsingName::<_, _, IShellItem>(&HSTRING::from(folder), None) {
        let _ = dialog.SetFolder(&dir);
    }
    dialog.Show(GetActiveWindow())?;
    let path = dialog.GetResult()?.GetDisplayName(SIGDN_FILESYSPATH)?;
    let text = path.to_string();
    CoTaskMemFree(Some(path.0.cast()));
    Ok(text?)
}
