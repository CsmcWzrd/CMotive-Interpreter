# Source-package fixture cache selection

The interrupted aggregate exposed a copied fixture bytecode cache as a protected input. The source package used the same overbroad fixture traversal. Its selector now excludes only case-sensitive `.pyc`/`.pyo` and files below exact `__pycache__` parent directories. An ordinary data file named `__pycache__`, uppercase `.PYC`, similar directories, and arbitrary source/binary data remain included.

One permanent regression packages seven retained fixture types, proves byte-identical ZIP output after cache-only edits/addition, and proves changes to each retained fixture change the package. All 17 distribution-tool methods passed once. Existing test method ASTs are unchanged. No compiler or VM executed, and no completed aggregate qualification is implied.
