## Python installation

From the repository root, use an activated Python virtual environment:

```bash
python -m pip install -e .
python -I -c 'import oculus_reader.reader; print(oculus_reader.reader.__file__)'
```

The reader uses ADB and the packaged APK. Device setup and Git LFS requirements are in the [repository README](../README.md).
Use [the Android project](../app_source/README.md) to build a custom APK.

## Scripts description

The script [reader.py](reader.py) will automatically install the APK to the connected Oculus Quest and start program. By default it uses the APK delivered with the repository. If you decide to compile your own version of the app with the code from *app_source* folder, please adjust the `APK_path` argument when running `OculusReader.install` function.

Use script [install.py](install.py) to reinstall or uninstall the APK from the connected Oculus Quest.
