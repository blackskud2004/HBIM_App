@echo off
rem Chay app HBIM Metadata (quan ly metadata HBIM theo 13 nhom)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Chua co moi truong. Dang tao...
    uv venv --python 3.12 .venv || goto :err
    uv pip install --python .venv\Scripts\python.exe -r requirements.txt || goto :err
)
start "" .venv\Scripts\pythonw.exe -m hbim_meta %*
exit /b 0
:err
echo Loi khi cai dat moi truong. Can cai uv: https://docs.astral.sh/uv/
pause
