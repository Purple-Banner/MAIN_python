import os
import re
import sys
import ast
import glob
import json
import socket
import subprocess
import time
import shutil
import tempfile
import threading

TARGET_FILENAME = "main.py"
HISTORY_FILENAME = ".recent_scripts.json"

# Папки, в которые менеджер вообще не будет заглядывать
IGNORED_DIRS = {
    '__pycache__', '.git', '.venv', 'venv', 'env',
    'libs', 'lib', 'site-packages', 'dist-packages', 'packages', 'vendor', 'third_party',
    'include', 'scripts', 'bin', 'share', 'etc',
    'node_modules', 'build', 'dist', '.idea', '.vscode', 'tests', 'test', '-bat_py-exe-'
}

# Словарь для пакетов, у которых имя при импорте отличается от названия в pip
IMPORT_TO_PIP_MAP = {
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "bs4": "beautifulsoup4",
    "yaml": "PyYAML",
    "dotenv": "python-dotenv",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "telebot": "pyTelegramBotAPI",
    "telegram": "python-telegram-bot",
    "discord": "discord.py",
    "vk_api": "vk-api",
    "win32api": "pywin32",
    "win32con": "pywin32",
    "win32gui": "pywin32",
    "win32com": "pywin32",
    "pywintypes": "pywin32",
    "fitz": "PyMuPDF",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "openpyxl": "openpyxl",
    "Crypto": "pycryptodome",
    "jwt": "PyJWT",
    "serial": "pyserial",
    "usb": "pyusb",
    "dateutil": "python-dateutil",
    "magic": "python-magic-bin" if os.name == "nt" else "python-magic",
    "youtube_dl": "youtube-dl",
    "yt_dlp": "yt-dlp",
    "googleapiclient": "google-api-python-client",
}

def get_system_python():
    """Возвращает путь к системному python.exe, даже если менеджер запущен как main.exe."""
    if not getattr(sys, "frozen", False):
        return sys.executable

    # 1. Ищем в PATH
    for cmd in ("python", "python3"):
        found = shutil.which(cmd)
        if found and "WindowsApps" not in found:
            return found

    # 2. Пробуем через py launcher на Windows
    if os.name == "nt":
        py_launcher = shutil.which("py")
        if py_launcher:
            try:
                res = subprocess.run(
                    [py_launcher, "-c", "import sys; print(sys.executable)"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=3
                )
                candidate = res.stdout.strip()
                if res.returncode == 0 and candidate and os.path.exists(candidate):
                    return candidate
            except Exception:
                pass

        # 3. Проверяем стандартные папки установки Python на Windows
        search_roots = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python"),
            os.path.expandvars(r"%PROGRAMFILES%"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%"),
            r"C:\\"
        ]
        for root in search_roots:
            if os.path.exists(root):
                matches = sorted(glob.glob(os.path.join(root, "Python3*", "python.exe")), reverse=True)
                if matches:
                    return matches[0]

    return None

def ensure_python_available():
    """Проверяет, найден ли системный Python для запуска и компиляции скриптов."""
    py_exe = get_system_python()
    if py_exe and os.path.exists(py_exe):
        return py_exe

    print("\n" + "=" * 60)
    print(" [ОШИБКА] В системе не найден установленный Python!")
    print(" Для запуска и компиляции скриптов установите Python с сайта python.org")
    print(" (при установке обязательно поставьте галочку 'Add Python to PATH').")
    print("=" * 60)
    input("\nНажмите Enter для возврата в меню...")
    return None

class Spinner:
    """Анимация загрузки \ | / - в отдельном потоке."""
    def __init__(self, message="Загрузка"):
        self.message = message
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._spin, daemon=True)

    def _spin(self):
        frames = ['\\', '|', '/', '-']
        idx = 0
        while not self.stop_event.is_set():
            sys.stdout.write(f"\r{self.message}... {frames[idx % len(frames)]}")
            sys.stdout.flush()
            idx += 1
            time.sleep(0.1)
        sys.stdout.write("\r" + " " * (len(self.message) + 10) + "\r")
        sys.stdout.flush()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop_event.set()
        self.thread.join()

def has_internet_connection(timeout=3.0):
    """Проверяет наличие доступа в интернет."""
    test_hosts = [("8.8.8.8", 53), ("1.1.1.1", 53), ("pypi.org", 443)]
    for host, port in test_hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False

def run_process_with_spinner(cmd, cwd=None, spinner_text="Выполнение"):
    """Запускает процесс, выводит его лог в реальном времени и держит спиннер \ | / - внизу."""
    frames = ['\\', '|', '/', '-']
    lock = threading.Lock()
    stop_event = threading.Event()
    output_lines = []
    spinner_len = len(spinner_text) + 12

    def spin_worker():
        idx = 0
        while not stop_event.is_set():
            with lock:
                if not stop_event.is_set():
                    sys.stdout.write(f"\r{spinner_text}... {frames[idx % len(frames)]}")
                    sys.stdout.flush()
            idx += 1
            time.sleep(0.1)

    process = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1
    )

    spin_thread = threading.Thread(target=spin_worker, daemon=True)
    spin_thread.start()

    try:
        for line in process.stdout:
            output_lines.append(line)
            with lock:
                sys.stdout.write("\r" + " " * spinner_len + "\r")
                sys.stdout.write(line)
                if not line.endswith("\n"):
                    sys.stdout.write("\n")
                sys.stdout.flush()
        process.wait()
    finally:
        stop_event.set()
        spin_thread.join()
        with lock:
            sys.stdout.write("\r" + " " * spinner_len + "\r")
            sys.stdout.flush()

    return process.returncode, "".join(output_lines)

def is_module_installed(py_exe, module_name, cli_name=None):
    """Проверяет, установлен ли Python-пакет или консольная команда."""
    res = subprocess.run(
        [py_exe, "-m", module_name, "--version"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    if res.returncode == 0:
        return True
    if cli_name and shutil.which(cli_name) is not None:
        return True
    return False

def is_importable(py_exe, module_name):
    """Проверяет, можно ли импортировать модуль в системном Python."""
    res = subprocess.run(
        [py_exe, "-c", f"import {module_name}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    return res.returncode == 0

def ensure_builder_available(py_exe, module_name, pip_name, cli_name=None):
    """Проверяет наличие сборщика; если его нет — пытается скачать через pip."""
    if is_module_installed(py_exe, module_name, cli_name):
        return True, ""

    print(f"[INFO] Библиотека {pip_name} не найдена. Проверяю доступ к интернету...")
    if not has_internet_connection():
        msg = f"Библиотека {pip_name} не установлена, а доступ к интернету отсутствует."
        print(f"[ERROR] {msg}")
        input("\nНажмите Enter для продолжения...")
        return False, msg

    print(f"[INSTALL] Скачивание и установка {pip_name}...")
    print("-" * 60)
    code, logs = run_process_with_spinner(
        [py_exe, "-m", "pip", "install", pip_name],
        spinner_text=f"Установка {pip_name}"
    )
    print("-" * 60)

    if code == 0 and is_module_installed(py_exe, module_name, cli_name):
        print(f"[OK] {pip_name} успешно установлен!\n")
        return True, logs

    msg = f"Не удалось установить {pip_name} через pip:\n{logs}"
    print(f"[WARNING] Не удалось установить {pip_name}.\n")
    return False, msg

def extract_script_imports(file_path):
    """Находит все импортируемые в скрипте модули через AST (включая импорты внутри функций и try/except)."""
    full_modules = set()
    top_packages = set()
    stdlib = getattr(sys, "stdlib_module_names", set())
    script_dir = os.path.dirname(os.path.abspath(file_path))

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read(), filename=file_path)

        for node in ast.walk(tree):
            names_to_check = []
            if isinstance(node, ast.Import):
                names_to_check = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names_to_check = [node.module]

            for mod_name in names_to_check:
                top_pkg = mod_name.split('.')[0]
                if top_pkg in stdlib or top_pkg == "__future__":
                    continue
                if (
                    os.path.exists(os.path.join(script_dir, f"{top_pkg}.py"))
                    or os.path.isdir(os.path.join(script_dir, top_pkg))
                ):
                    continue
                full_modules.add(mod_name)
                top_packages.add(top_pkg)
    except Exception:
        pass

    return sorted(full_modules), sorted(top_packages)

def prepare_script_dependencies(py_exe, file_path):
    """Находит все библиотеки скрипта и при необходимости скачивает отсутствующие через pip."""
    full_modules, top_packages = extract_script_imports(file_path)
    if not top_packages:
        return full_modules, top_packages

    missing_pkgs = [pkg for pkg in top_packages if not is_importable(py_exe, pkg)]
    if not missing_pkgs:
        return full_modules, top_packages

    print(f"[INFO] Обнаружены неустановленные библиотеки скрипта: {', '.join(missing_pkgs)}")
    print("[INFO] Проверяю доступ к интернету для их загрузки...")

    if not has_internet_connection():
        print("[ERROR] Нет доступа к интернету! Не удалось скачать недостающие библиотеки.")
        input("\nНажмите Enter, чтобы продолжить сборку без них...")
        return full_modules, top_packages

    for pkg in missing_pkgs:
        pip_pkg = IMPORT_TO_PIP_MAP.get(pkg, pkg)
        print(f"[INSTALL] Установка библиотеки '{pip_pkg}' (для import {pkg})...")
        print("-" * 60)
        code, _ = run_process_with_spinner(
            [py_exe, "-m", "pip", "install", pip_pkg],
            spinner_text=f"Установка {pip_pkg}"
        )
        print("-" * 60)
        if code == 0 and is_importable(py_exe, pkg):
            print(f"[OK] Библиотека '{pip_pkg}' успешно установлена!\n")
        else:
            print(f"[WARNING] Не удалось автоматически установить '{pip_pkg}'.\n")

    return full_modules, top_packages

def get_history_file_path():
    """Возвращает путь к файлу истории в системной локальной папке пользователя."""
    if os.name == "nt":
        app_data = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        storage_dir = os.path.join(app_data, "PyScriptManager")
    else:
        storage_dir = os.path.join(os.path.expanduser("~"), ".cache", "py_script_manager")
    os.makedirs(storage_dir, exist_ok=True)
    return os.path.join(storage_dir, HISTORY_FILENAME)

def load_recent_history(base_dir=None):
    """Загружает историю времени последнего использования скриптов."""
    if base_dir:
        old_path = os.path.join(base_dir, HISTORY_FILENAME)
        new_path = get_history_file_path()
        if os.path.exists(old_path):
            try:
                if not os.path.exists(new_path):
                    shutil.move(old_path, new_path)
                else:
                    os.remove(old_path)
            except Exception:
                pass

    history_path = get_history_file_path()
    if os.path.exists(history_path):
        try:
            with open(history_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}

def update_recent_history(base_dir, file_path):
    """Обновляет метку времени последнего использования для выбранного файла."""
    history_path = get_history_file_path()
    history = load_recent_history(base_dir)
    norm_path = os.path.normcase(os.path.abspath(file_path))
    history[norm_path] = time.time()
    try:
        with open(history_path, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def restart_script(target_name: str = TARGET_FILENAME) -> None:
    """Перезапускает менеджер прямо в текущем окне консоли без раздвоения окон."""
    clear_screen()
    main()
    os._exit(0)

def has_entry_point(file_path):
    """Проверяет наличие точки входа __main__ или метки # @runnable."""
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
            if '# @runnable' in content or re.search(r'if\s+__name__\s*==\s*[\'"]__main__[\'"]\s*:', content):
                return True
    except Exception:
        pass
    return False

def find_py_files(base_dir, history=None):
    """Умный поиск скриптов с сортировкой: недавно использованные — в самом верху."""
    py_files = []
    if not os.path.exists(base_dir):
        return py_files

    if history is None:
        history = {}

    for root, dirs, files in os.walk(base_dir):
        if '.pyignore' in files or 'pyvenv.cfg' in files:
            dirs[:] = []
            continue

        dirs[:] = [
            d for d in dirs 
            if d.lower() not in IGNORED_DIRS and not d.startswith(('.', '_'))
        ]

        valid_py = [
            f for f in files
            if f.endswith('.py') and not f.startswith('_') and not f.endswith('_fixed.py')
        ]

        is_root_dir = (os.path.abspath(root) == os.path.abspath(base_dir))

        if is_root_dir or len(valid_py) == 1:
            selected = valid_py
        else:
            with_main = [
                f for f in valid_py 
                if f.lower() == 'main.py' or has_entry_point(os.path.join(root, f))
            ]
            if with_main:
                selected = with_main
            else:
                selected = [f for f in valid_py if f.lower() in ('run.py', 'app.py', 'start.py')]

        for file in selected:
            full_path = os.path.join(root, file)
            short_name, _ = os.path.splitext(file)
            norm_path = os.path.normcase(os.path.abspath(full_path))
            last_used = history.get(norm_path, 0)
            py_files.append({
                'full_path': full_path,
                'name': short_name,
                'last_used': last_used
            })

        if not is_root_dir and selected:
            dirs[:] = []

    py_files.sort(key=lambda item: (-item['last_used'], item['name'].lower()))
    return py_files

def clear_screen():
    """Очищает окно терминала."""
    os.system('cls' if os.name == 'nt' else 'clear')

def set_terminal_title(title):
    """Меняет заголовок окна консоли."""
    if os.name == 'nt':
        os.system(f'title {title}')

def _has_balanced_brackets(text):
    """Проверяет, закрыты ли все скобки (), [], {} в строке вне строковых литералов."""
    stack = []
    pairs = {')': '(', ']': '[', '}': '{'}
    in_quote = None
    escape = False

    for ch in text:
        if escape:
            escape = False
            continue
        if ch == '\\':
            escape = True
            continue
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
            continue
        if ch in '([{':
            stack.append(ch)
        elif ch in ')]}':
            if not stack or stack[-1] != pairs[ch]:
                return False
            stack.pop()

    return len(stack) == 0 and in_quote is None

def autofix_python_code(source_code):
    """Пытается автоматически исправить лёгкие ошибки и проблемы совместимости с EXE."""
    changes = []
    code = source_code

    # 1. Заменяем табуляцию на 4 пробела
    if '\t' in code:
        code = code.replace('\t', '    ')
        changes.append("Заменены табуляции на 4 пробела")

    # 2. Добавляем декларацию UTF-8 в начало, если её нет
    lines_check = code.splitlines()
    first_line = next(iter(lines_check), '')
    if not re.match(r'^#.*coding[:=]', first_line):
        code = "# -*- coding: utf-8 -*-\n" + code
        changes.append("Добавлена кодировка UTF-8 в начало файла")

    # 3. Исправляем передачу sys.argv без индекса в функции путей
    idx_zero = "[" + "0" + "]"
    new_code, count_argv = re.subn(
        r'(os\.path\.(?:abspath|dirname|basename|realpath|exists|isfile)\s*\(\s*)sys\.argv(\s*\))',
        rf'\1sys.argv{idx_zero}\2',
        code
    )
    if count_argv:
        code = new_code
        changes.append(f"Добавлен индекс {idx_zero} к sys.argv ({count_argv} шт.)")

    # 4. Исправляем одиночное присваивание os.path.splitext(...) без
    new_code, count_split = re.subn(
        r'^(\s*[a-zA-Z_]\w*\s*=\s*os\.path\.splitext\([^)\n]+\))\s*$',
        rf'\1{idx_zero}',
        code,
        flags=re.MULTILINE
    )
    if count_split:
        code = new_code
        changes.append(f"Добавлен индекс {idx_zero} к os.path.splitext ({count_split} шт.)")

    # 5. Заменяем exit() / quit() на sys.exit() и безопасно добавляем import sys
    new_code, count_exit = re.subn(r'(?<![\.\w])(?:exit|quit)\s*\(', 'sys.exit(', code)
    if count_exit:
        code = new_code
        if not re.search(r'^\s*import\s+.*\bsys\b', code, re.MULTILINE):
            lines = code.splitlines(keepends=True)
            insert_idx = 0
            for i, line in enumerate(lines):
                if line.startswith('#') or 'from __future__' in line:
                    insert_idx = i + 1
                elif line.strip():
                    break
            lines.insert(insert_idx, "import sys\n")
            code = "".join(lines)
        changes.append(f"Заменены exit()/quit() на sys.exit() ({count_exit} шт.)")

    # 6. Добавляем freeze_support(), если используется multiprocessing
    if 'multiprocessing' in code and 'freeze_support' not in code:
        new_code, count_mp = re.subn(
            r'(if\s+__name__\s*==\s*[\'"]__main__[\'"]\s*:\s*\n)',
            r'\1    import multiprocessing; multiprocessing.freeze_support()\n',
            code
        )
        if count_mp:
            code = new_code
            changes.append("Добавлен multiprocessing.freeze_support()")

    # 7. Проверяем синтаксис через ast.parse; аккуратно восстанавливаем только очевидные ':'
    try:
        ast.parse(code)
    except SyntaxError:
        lines = code.splitlines()
        fixed_lines = []
        colon_fixed = 0
        block_kw = re.compile(r'^\s*(if|elif|else|for|while|def|class|try|except|finally|with)\b.*[^:\\\s]\s*$')

        for line in lines:
            before_comment, comment_sep, comment_text = line.partition('#')
            stripped = before_comment.rstrip()

            if (
                block_kw.match(stripped)
                and not stripped.endswith(('(', '[', '{', ',', '\\', ';'))
                and _has_balanced_brackets(stripped)
            ):
                trailing_ws = before_comment[len(stripped):]
                line = f"{stripped}:{trailing_ws}{comment_sep}{comment_text}"
                colon_fixed += 1

            fixed_lines.append(line)

        if colon_fixed:
            candidate_code = '\n'.join(fixed_lines) + '\n'
            try:
                ast.parse(candidate_code)
                code = candidate_code
                changes.append(f"Восстановлены пропущенные двоеточия ':' ({colon_fixed} шт.)")
            except SyntaxError:
                pass

    return code, changes

def cleanup_build_artifacts(temp_dir, script_dir=None):
    """Удаляет все временные папки и кэш, созданные во время компиляции."""
    shutil.rmtree(temp_dir, ignore_errors=True)
    if script_dir:
        shutil.rmtree(os.path.join(script_dir, "__pycache__"), ignore_errors=True)

def find_script_icon(file_path):
    """Ищет icon.ico рядом с компилируемым скриптом."""
    script_dir = os.path.dirname(os.path.abspath(file_path))
    icon_path = os.path.join(script_dir, "icon.ico")
    if os.path.isfile(icon_path):
        return icon_path
    return None

def build_with_pyinstaller(
    py_exe, file_path, file_name, target_dir, temp_dir,
    detected_modules=None, extra_hidden_imports=None, noconsole=False, icon_path=None
):
    """Пробует собрать через PyInstaller строго внутри temp_dir (внутри -bat_py-exe-)."""
    output_exe = os.path.join(target_dir, f"{file_name}.exe")
    if os.path.exists(output_exe):
        try:
            os.remove(output_exe)
        except Exception:
            pass

    available, install_err = ensure_builder_available(py_exe, "PyInstaller", "pyinstaller", "pyinstaller")
    if not available:
        return False, install_err, None

    all_hidden = set(detected_modules or [])
    if extra_hidden_imports:
        all_hidden.update(extra_hidden_imports)

    pyinst_work = os.path.join(temp_dir, "pyinstaller_work")
    pyinst_spec = os.path.join(temp_dir, "pyinstaller_spec")
    os.makedirs(pyinst_work, exist_ok=True)
    os.makedirs(pyinst_spec, exist_ok=True)

    flags_info = []
    if noconsole:
        flags_info.append("без консоли")
    if icon_path:
        flags_info.append("с иконкой")
    suffix = f" ({', '.join(flags_info)})" if flags_info else ""

    print(f"[TRY] Запуск PyInstaller{suffix}...")
    if all_hidden:
        print(f"[INFO] Подключаемые модули: {', '.join(sorted(all_hidden))}")
    print("-" * 60)

    cmd = [
        py_exe, "-m", "PyInstaller",
        "--onefile",
        "--distpath", target_dir,
        "--workpath", pyinst_work,
        "--specpath", pyinst_spec,
        "--paths", os.path.dirname(os.path.abspath(file_path)),
    ]
    if noconsole:
        cmd.append("--noconsole")
    if icon_path:
        cmd.extend(["--icon", icon_path])
    for mod in sorted(all_hidden):
        cmd.extend(["--hidden-import", mod])
    cmd.append(file_path)

    _, logs = run_process_with_spinner(
        cmd, cwd=temp_dir, spinner_text=f"Сборка {file_name}.exe (PyInstaller)"
    )
    print("-" * 60)

    if os.path.exists(output_exe):
        return True, logs, output_exe

    print("[WARNING] Сборка через PyInstaller не удалась.\n")
    return False, logs, None

def build_with_cxfreeze(
    py_exe, file_path, file_name, target_dir, temp_dir,
    detected_modules=None, extra_hidden_imports=None, noconsole=False, icon_path=None
):
    """Пробует собрать через cx_Freeze строго внутри temp_dir и переносит сборку в target_dir."""
    available, install_err = ensure_builder_available(py_exe, "cx_Freeze", "cx_Freeze", "cxfreeze")
    if not available:
        return False, install_err, None

    all_includes = set(detected_modules or [])
    if extra_hidden_imports:
        all_includes.update(extra_hidden_imports)

    flags_info = []
    if noconsole:
        flags_info.append("без консоли")
    if icon_path:
        flags_info.append("с иконкой")
    suffix = f" ({', '.join(flags_info)})" if flags_info else ""

    print(f"[TRY] Запуск cx_Freeze{suffix}...")
    if all_includes:
        print(f"[INFO] Подключаемые модули: {', '.join(sorted(all_includes))}")
    print("-" * 60)

    cx_out_dir = os.path.join(temp_dir, "cx_out")
    if os.path.exists(cx_out_dir):
        shutil.rmtree(cx_out_dir, ignore_errors=True)

    script_dir = os.path.dirname(os.path.abspath(file_path))
    cmd = [
        py_exe, "-m", "cx_Freeze",
        f"--script={file_path}",
        f"--target-dir={cx_out_dir}",
        f"--target-name={file_name}.exe",
        f"--include-path={script_dir}",
    ]
    if icon_path:
        cmd.append(f"--icon={icon_path}")
    if all_includes:
        cmd.append(f"--includes={','.join(sorted(all_includes))}")
    if os.name == "nt":
        cmd.append("--base-name=Win32GUI" if noconsole else "--base-name=console")

    _, logs = run_process_with_spinner(
        cmd, cwd=temp_dir, spinner_text=f"Сборка {file_name}.exe (cx_Freeze)"
    )
    print("-" * 60)

    cx_exe = os.path.join(cx_out_dir, f"{file_name}.exe")
    if os.path.exists(cx_exe):
        cx_bundle_dir = os.path.join(target_dir, f"{file_name}_cx_build")
        if os.path.exists(cx_bundle_dir):
            shutil.rmtree(cx_bundle_dir, ignore_errors=True)
        shutil.move(cx_out_dir, cx_bundle_dir)
        final_exe = os.path.join(cx_bundle_dir, f"{file_name}.exe")
        return True, logs, final_exe

    print("[WARNING] Сборка через cx_Freeze не удалась.\n")
    return False, logs, None

def compile_to_exe(file_path, file_name, base_dir, noconsole=False, use_icon=False):
    """Компилирует .py в .exe прямо рядом с исходником; временные файлы создаются в системном TEMP и удаляются."""
    clear_screen()
    mode_parts = ["без консоли" if noconsole else "с консолью"]
    if use_icon:
        mode_parts.append("с иконкой")
    mode_label = ", ".join(mode_parts)
    set_terminal_title(f"Сборка EXE ({mode_label}): {file_name}")

    py_exe = ensure_python_available()
    if not py_exe:
        set_terminal_title("Менеджер скриптов Python")
        return

    if not file_path.lower().endswith(".py") or not os.path.exists(file_path):
        print("=" * 60)
        print(f" [ОШИБКА] Исходный файл .py не найден: {file_path}")
        print("=" * 60)
        input("\nНажмите Enter для возврата в меню...")
        set_terminal_title("Менеджер скриптов Python")
        return

    target_dir = os.path.dirname(os.path.abspath(file_path))

    icon_path = None
    if use_icon:
        icon_path = find_script_icon(file_path)
        if not icon_path:
            print("=" * 60)
            print(f" [WARNING] Файл icon.ico не найден в папке: {target_dir}")
            print(" Сборка будет продолжена со стандартной иконкой.")
            print("=" * 60 + "\n")

    temp_dir = tempfile.mkdtemp(prefix="py_exe_build_")

    pyinstaller_error_log = ""
    cxfreeze_error_log = ""

    print("=" * 60)
    print(f" КОМПИЛЯЦИЯ В EXE: {file_name}.py [{mode_label.upper()}]")
    print(f" Python: {py_exe}")
    if icon_path:
        print(f" Иконка: {icon_path}")
    print(f" Папка назначения: {target_dir}")
    print("=" * 60 + "\n")

    # Шаг 0: Находим все импорты скрипта и скачиваем недостающие библиотеки
    detected_modules, _ = prepare_script_dependencies(py_exe, file_path)

    # Попытка №1: PyInstaller на оригинале
    file_converted, pyinst_logs, final_exe_path = build_with_pyinstaller(
        py_exe, file_path, file_name, target_dir, temp_dir,
        detected_modules=detected_modules, noconsole=noconsole, icon_path=icon_path
    )
    pyinstaller_error_log = pyinst_logs
    extra_missing_mods = []

    used_autofix = False
    fixed_copy_path = os.path.join(target_dir, f"{file_name}_fixed.py")

    # Попытка №2: если PyInstaller не справился — лечим код, докачиваем модули и повторяем PyInstaller
    if not file_converted:
        print("=" * 60)
        print(" [AUTO-FIX] Проверка кода и логов на скрытые зависимости...")
        print("=" * 60)
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                orig_code = f.read()

            fixed_code, changes = autofix_python_code(orig_code)
            extra_missing_mods = list(set(re.findall(r"No module named ['\"]([^'\"]+)['\"]", pyinstaller_error_log)))

            for mod in extra_missing_mods:
                top_mod = mod.split('.')[0]
                if not is_importable(py_exe, top_mod) and has_internet_connection():
                    pip_pkg = IMPORT_TO_PIP_MAP.get(top_mod, top_mod)
                    print(f"[INSTALL] Доустановка модуля из лога ошибок: {pip_pkg}...")
                    run_process_with_spinner(
                        [py_exe, "-m", "pip", "install", pip_pkg],
                        spinner_text=f"Установка {pip_pkg}"
                    )

            if changes or extra_missing_mods:
                temp_py_copy = os.path.join(temp_dir, f"{file_name}.py")
                with open(temp_py_copy, "w", encoding="utf-8") as f:
                    f.write(fixed_code)

                for ch in changes:
                    print(f"  + Исправлено: {ch}")
                if extra_missing_mods:
                    print(f"  + Добавлены скрытые импорты: {', '.join(extra_missing_mods)}")
                print()

                file_converted, fix_logs, final_exe_path = build_with_pyinstaller(
                    py_exe, temp_py_copy, file_name, target_dir, temp_dir,
                    detected_modules=detected_modules,
                    extra_hidden_imports=extra_missing_mods,
                    noconsole=noconsole,
                    icon_path=icon_path
                )
                if fix_logs:
                    pyinstaller_error_log += "\n--- Попытка после AUTO-FIX ---\n" + fix_logs

                if file_converted:
                    used_autofix = True
                    with open(fixed_copy_path, "w", encoding="utf-8") as f:
                        f.write(fixed_code)
            else:
                print(" [INFO] Автоматических исправлений не требуется.\n")
        except Exception as e:
            print(f" [WARNING] Ошибка при попытке автоисправления: {e}\n")

    # Попытка №3: если PyInstaller так и не собрал — пробуем cx_Freeze
    if not file_converted:
        source_for_cx = fixed_copy_path if used_autofix and os.path.exists(fixed_copy_path) else file_path
        file_converted, cx_logs, final_exe_path = build_with_cxfreeze(
            py_exe, source_for_cx, file_name, target_dir, temp_dir,
            detected_modules=detected_modules,
            extra_hidden_imports=extra_missing_mods,
            noconsole=noconsole,
            icon_path=icon_path
        )
        cxfreeze_error_log = cx_logs

    # --- Полная очистка всех временных файлов и кэша ---
    print("\n[CLEANUP] Удаление всех временных файлов сборки и кэша...")
    cleanup_build_artifacts(temp_dir, target_dir)

    print("\n" + "=" * 60)
    if file_converted:
        print(f" [УСПЕХ] Собрано ({mode_label}): {final_exe_path}")
        if used_autofix:
            print(f" [INFO] Использована исправленная копия: {fixed_copy_path}")
        print("=" * 60)
        input("\nНажмите Enter для возврата в меню...")
    else:
        print(f" [ОШИБКА] Не удалось скомпилировать {file_name}.py ни одним из сборщиков!")
        print("=" * 60)

        print("\n" + "#" * 60)
        print(" ОШИБКА PYINSTALLER:")
        print("#" * 60)
        print(pyinstaller_error_log.strip() if pyinstaller_error_log.strip() else "(Лог PyInstaller пуст)")

        print("\n" + "#" * 60)
        print(" ОШИБКА CX_FREEZE:")
        print("#" * 60)
        print(cxfreeze_error_log.strip() if cxfreeze_error_log.strip() else "(Лог cx_Freeze пуст)")
        print("#" * 60)

        input("\nИзучите ошибки выше и нажмите Enter для возврата в меню...")

    set_terminal_title("Менеджер скриптов Python")

def intercept_restart_bat(script_dir, fallback_path):
    """Перехватывает временный _restart_*.bat / .sh и возвращает путь для перезапуска в текущем окне."""
    patterns = [
        os.path.join(script_dir, "_restart_*.bat"),
        os.path.join(script_dir, "_restart_*.sh"),
        os.path.join(tempfile.gettempdir(), "_restart_*.bat"),
    ]
    
    found_files = []
    for pattern in patterns:
        found_files.extend(glob.glob(pattern))

    if not found_files:
        return None

    newest_bat = max(found_files, key=os.path.getmtime)
    if time.time() - os.path.getmtime(newest_bat) > 5:
        return None

    target_to_run = fallback_path
    try:
        with open(newest_bat, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
            match = re.search(r'([^\s"\']+\.py)', content, re.IGNORECASE)
            if match:
                extracted = match.group(1)
                if not os.path.isabs(extracted):
                    extracted = os.path.join(script_dir, extracted)
                if os.path.exists(extracted):
                    target_to_run = extracted
    except Exception:
        pass

    for f_path in found_files:
        try:
            os.remove(f_path)
        except Exception:
            pass

    return target_to_run

def run_file(file_path, file_name):
    """Запускает скрипт через системный Python, перехватывает рестарт и останавливается при ошибках."""
    py_exe = ensure_python_available()
    if not py_exe:
        return

    current_path = file_path
    current_name = file_name

    while True:
        script_dir = os.path.dirname(current_path)
        clear_screen()
        
        print("=" * 60)
        print(f" ЗАПУСК: {current_name}")
        print("=" * 60 + "\n")
        
        set_terminal_title(f"Запуск: {current_name}")

        try:
            process = subprocess.Popen(
                [py_exe, current_path],
                cwd=script_dir,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
            )
            process.wait()

            time.sleep(0.15)
            restarted_target = intercept_restart_bat(script_dir, current_path)

            if restarted_target:
                current_path = restarted_target
                current_name, _ = os.path.splitext(os.path.basename(current_path))
                print("\n" + "=" * 60)
                with Spinner(f"Перехвачен рестарт! Перезапуск {current_name}"):
                    time.sleep(1.5)
                continue

            if process.returncode != 0:
                print("\n" + "=" * 60)
                print(f" [ОШИБКА] Скрипт '{current_name}' аварийно завершился (код: {process.returncode}).")
                print(" Текст ошибки (Traceback) выведен выше.")
                print("=" * 60)
                input("\nНажмите Enter, чтобы закрыть окно ошибки и вернуться в меню...")
            
            break

        except KeyboardInterrupt:
            print("\n" + "=" * 60)
            print(" [ПРЕРВАНО] Выполнение остановлено пользователем (Ctrl+C).")
            print("=" * 60)
            input("\nНажмите Enter для возврата в меню...")
            break
        except Exception as e:
            print(f"\n[КРИТИЧЕСКИЙ СБОЙ ЗАПУСКА] Не удалось запустить процесс: {e}")
            input("\nНажмите Enter для возврата в меню...")
            break
        finally:
            set_terminal_title("Менеджер скриптов Python")

def get_vscode_path():
    """Ищет исполняемый файл VS Code в PATH или стандартных папках установки."""
    code_cmd = shutil.which('code')
    if code_cmd:
        return code_cmd

    if os.name == 'nt':
        possible_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
            os.path.expandvars(r"%PROGRAMFILES%\Microsoft VS Code\Code.exe"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft VS Code\Code.exe"),
        ]
        for path in possible_paths:
            if os.path.exists(path):
                return path
    return None

def open_in_editor(file_path, file_name):
    """Открывает файл вкладкой в текущем окне VS Code, не привязывая процесс к консоли."""
    print(f"\nОткрытие {file_name} в редакторе...")
    vscode_path = get_vscode_path()

    popen_kwargs = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == 'nt':
        popen_kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        popen_kwargs["start_new_session"] = True

    opened = False
    if vscode_path:
        try:
            subprocess.Popen([vscode_path, file_path], **popen_kwargs)
            opened = True
        except Exception:
            pass

    if not opened:
        try:
            if os.name == 'nt':
                subprocess.Popen(['notepad.exe', file_path], **popen_kwargs)
            else:
                editor = 'open' if sys.platform == 'darwin' else 'xdg-open'
                subprocess.Popen([editor, file_path], **popen_kwargs)
            opened = True
        except Exception as e:
            print(f"Не удалось открыть файл: {e}")

    time.sleep(0.5)
    sys.stdout.flush()

def open_file_location(file_path, file_name):
    """Открывает проводник и выделяет нужный файл."""
    with Spinner(f"Открытие папки {file_name}"):
        try:
            if os.name == 'nt':
                subprocess.Popen(['explorer', '/select,', os.path.normpath(file_path)])
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', '-R', file_path])
            else:
                subprocess.Popen(['xdg-open', os.path.dirname(file_path)])
            time.sleep(1.0)
        except Exception as e:
            print(f"\nНе удалось открыть папку: {e}")
            time.sleep(2)

def resolve_script(query, files):
    """Находит скрипт по номеру или имени."""
    if query.isdigit():
        choice_idx = int(query) - 1
        if 0 <= choice_idx < len(files):
            return files[choice_idx]['full_path'], files[choice_idx]['name']
    else:
        for file_info in files:
            if file_info['name'].lower() == query.lower():
                return file_info['full_path'], file_info['name']
    return None, ""

def main():
    is_frozen = getattr(sys, "frozen", False)
    self_path = os.path.abspath(sys.executable if is_frozen else __file__)
    self_name, _ = os.path.splitext(os.path.basename(self_path))
    current_dir = os.path.dirname(self_path)
    source_py_path = os.path.join(current_dir, TARGET_FILENAME) if is_frozen else self_path

    os.chdir(current_dir)
    target_dir = os.path.join(current_dir, 'py')

    set_terminal_title("Менеджер скриптов Python")

    while True:
        clear_screen()

        if not os.path.exists(target_dir):
            os.makedirs(target_dir, exist_ok=True)
            print(f"[INFO] Создана папка '{target_dir}' для ваших скриптов.\n")

        history = load_recent_history(current_dir)
        files = find_py_files(target_dir, history)

        if not files:
            print("В папке 'py' пока нет запускаемых .py файлов.")
            print("Добавьте туда скрипты и нажмите Enter для обновления (или '0' для выхода).")
        else:
            print("Доступные скрипты (недавние сверху):")
            for idx, file_info in enumerate(files, start=1):
                print(f"{idx}. {file_info['name']}")

        user_input = input("\nВведите номер файла или его название (или '0' для закрытия): ").strip()

        if user_input == "":
            continue
        elif user_input == "0":
            print("Выход из программы...")
            break
        elif user_input == "00":
            if os.path.exists(source_py_path):
                open_in_editor(source_py_path, os.path.splitext(os.path.basename(source_py_path))[0])
            else:
                print("\n[INFO] Исходный файл main.py не найден рядом с программой.")
                time.sleep(1.5)
            continue
        elif user_input == "000":
            open_file_location(self_path, self_name)
            continue
        elif user_input.lower() in ("0000", "0000n", "0000i", "0000ni", "0000in"):
            if os.path.exists(source_py_path):
                flags = user_input[4:].lower()
                src_name = os.path.splitext(os.path.basename(source_py_path))[0]
                compile_to_exe(
                    source_py_path,
                    src_name,
                    current_dir,
                    noconsole=("n" in flags),
                    use_icon=("i" in flags),
                )
            else:
                print("\n[INFO] Исходный файл main.py не найден для пересборки.")
                time.sleep(1.5)
            continue
        elif user_input == "00000":
            with Spinner("Перезапуск менеджера"):
                time.sleep(0.5)
            restart_script(os.path.basename(self_path))

        if not files:
            print("\nСписок скриптов пуст.")
            time.sleep(1.2)
            continue

        mode = "run"
        noconsole = False
        use_icon = False
        query = user_input

        if user_input.startswith("000") and len(user_input) > 3:
            mode = "compile"
            query = user_input[3:]
        elif user_input.startswith("00") and len(user_input) > 2:
            mode = "location"
            query = user_input[2:]
        elif user_input.startswith("0") and len(user_input) > 1:
            mode = "edit"
            query = user_input[1:]

        selected_file, selected_name = resolve_script(query, files)

        if not selected_file and mode == "compile" and len(query) > 1:
            match_flags = re.search(r"([ni]{1,2})$", query, re.IGNORECASE)
            if match_flags:
                flags = match_flags.group(1).lower()
                if len(set(flags)) == len(flags):
                    base_query = query[:-len(flags)]
                    if base_query:
                        selected_file, selected_name = resolve_script(base_query, files)
                        if selected_file:
                            noconsole = ("n" in flags)
                            use_icon = ("i" in flags)

        if selected_file:
            update_recent_history(current_dir, selected_file)
            if mode == "compile":
                compile_to_exe(
                    selected_file,
                    selected_name,
                    current_dir,
                    noconsole=noconsole,
                    use_icon=use_icon,
                )
            elif mode == "location":
                open_file_location(selected_file, selected_name)
            elif mode == "edit":
                open_in_editor(selected_file, selected_name)
            else:
                run_file(selected_file, selected_name)
        else:
            print("\nФайл не найден. Убедитесь, что ввели правильный номер или имя.")
            time.sleep(1.2)

if __name__ == "__main__":
    main()
