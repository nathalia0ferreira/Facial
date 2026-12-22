@echo off
REM abrir.bat - abre o aplicativo de reconhecimento facial (prototipo)
REM Basta dar dois cliques neste arquivo.

cd /d "%~dp0"

echo Rodando a partir da pasta: %cd%
echo (se voce tem mais de uma copia desta pasta no PC, confirme que e a certa)
echo.

REM Remove cache de bytecode compilado, para garantir que o Python sempre
REM rode a versao mais recente dos arquivos .py (evita rodar codigo antigo
REM em cache mesmo depois de os arquivos terem sido atualizados).
echo Limpando cache antigo...
for %%D in (__pycache__ facial\__pycache__ scripts\__pycache__ tests\__pycache__) do (
    if exist "%%D" rmdir /s /q "%%D"
)

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo Python nao foi encontrado no sistema.
    echo Instale o Python em https://www.python.org/downloads/ e tente novamente.
    pause
    exit /b 1
)

echo Verificando dependencias...
python -m pip install -r requirements.txt --quiet
if %errorlevel% neq 0 (
    echo.
    echo Houve um erro ao instalar as dependencias. Veja a mensagem acima.
    pause
    exit /b 1
)

echo Abrindo o aplicativo...
python main.py

if %errorlevel% neq 0 (
    echo.
    echo O aplicativo fechou com um erro. Veja a mensagem acima.
    pause
)
