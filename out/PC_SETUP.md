# Подключение ПК (Fedora Kinoite) к m1n1

Схема работы: Mac загружен в m1n1 (TEST MACOS), всё запускается на ПК, результат — один архив.
Потом Mac загружается в обычную macOS, архив кладётся на Mac, и я его разбираю.

## 1. Распаковать код (один раз)

Содержимое папки `out` с Mac лежит на ПК в `~/Desktop/mac new`:

```bash
mkdir -p ~/macfix && tar -xzf ~/Desktop/"mac new"/m1n1-t6050.tar.gz -C ~/macfix
```

```bash
cp ~/Desktop/"mac new"/pc_run_probe.sh ~/macfix/ && chmod +x ~/macfix/pc_run_probe.sh
```

Проверка: `ls ~/macfix/m1n1-t6050/proxyclient/tools/t6050_probe.py` должен вывести путь без ошибки.

Итоговая структура на ПК (все мои будущие команды рассчитаны на неё):

```
~/macfix/m1n1-t6050/     код m1n1 и proxyclient
~/macfix/pc_run_probe.sh обёртка запуска
~/macfix/results/        сюда складываются результаты
```

## 2. Настройка хоста (один раз, вне toolbox)

Правило udev: m1n1 появится как `/dev/m1n1` с доступом без root (в том числе из toolbox):

```bash
sudo cp ~/Desktop/"Macos fix"/out/99-m1n1-local.rules /etc/udev/rules.d/ && sudo udevadm control --reload-rules
```

```bash
sudo systemctl disable --now ModemManager
```

## 3. Контейнер с Python (один раз)

```bash
toolbox create m1n1
```

```bash
toolbox run -c m1n1 sudo dnf install -y python3-pyserial python3-construct python3-pip
```

```bash
toolbox run -c m1n1 pip install --user asn1
```

## 4. Каждый запуск

1. Загрузить MacBook в TEST MACOS, дождаться `Running proxy...`.
2. Подключить кабель к ПК. Если порт не появится — пробовать другие порты USB‑C на MacBook.
3. На ПК:

```bash
~/macfix/pc_run_probe.sh
```

Скрипт сам проверит порт, запустит пробу и в конце напишет путь к архиву вида
`~/macfix/results/20261022-180000-probe.tar.gz`.

4. Скопировать этот архив на Mac (тем же способом, что и папку `mac new`), загрузить Mac в обычную
macOS и написать мне, где лежит архив.

В архиве есть дерево устройств с ECID и серийными номерами — передавать только сюда.

## 5. Этап 2: прямая загрузка Linux (вывод на экран MacBook)

Для запуска ядра нужна только папка `kernel` (плюс уже распакованный `~/macfix/m1n1-t6050`).
В ней: `pc_boot_linux.sh`, `t6050_linux.py`, `build/Image.gz`, `build/t6050-j714c.dtb`,
`build/initramfs.cpio.gz`. Скрипт берёт файлы рядом с собой, папку можно положить куда угодно.

1. MacBook: включить в TEST MACOS, дождаться `Running proxy...`, подключить кабель.
2. ПК (если папка `kernel` лежит в `~/Desktop/"Macos fix"`):

```bash
~/Desktop/"Macos fix"/kernel/pc_boot_linux.sh
```

3. После строки `Booting Linux` смотреть на экран MacBook. Подождать ~30 секунд и сфотографировать
экран целиком.
4. Выключить MacBook долгим нажатием кнопки питания.
