# Original example acceptance inventory

**This is a check-only inventory, not an execution or full-language-parity result.**

Historical inventory (pre-P2-156; see the current numbered corpus for new Extern support). The run checked all **165** supplied example source/header bodies. **152** were accepted by `--check`; **13** were rejected. No example was executed.

## Method and scope

- Input: unchanged `vendor/cmotive-frontend-0.3.0-source.zip`, members under `cmotive-0.3.0-selfhost/examples/`.
- Includes all case-insensitive `.CMOT`, `.CMTV`, `.HMOT`, and `.HMTV` extensions, including package helper sources and headers.
- Every original body byte is preserved. Temporary copies receive only the required first/last interpreter marker lines and, where needed, a separator newline.
- Standard packages resolve through `stdlib/include`. Local examples and headers are materialized in their original relative layout; `examples/headers` is an additional include root.
- Inputs without a `main` identifier outside comments/strings use `--library`. Source bodies, function names, imports, and API calls are not repaired.
- `--check` performs frontend/declaration/symbol checks and generates PIR internally; it stops before Parrot bytecode assembly, archive creation, and program execution.
- Rejections record the first diagnostic. A category describes the observed rejection, not every possible defect and not proof of what the old native compiler correctly implemented.
- `UNSUPPORTED_GRAMMAR_OR_API` remains a rejected source-support gap even when the old frontend only accepted and ignored the syntax. The per-case original-support assessment records that distinction.
- Original manifest verification claims are retained only as historical metadata; they are not inherited as current passes.

## Counts

| Category | Sources |
|---|---:|
| `ACCEPTED_CHECK_ONLY` | 152 |
| `INTENTIONAL_NATIVE_BOUNDARY` | 1 |
| `INTENTIONAL_INCLUDE_POLICY` | 3 |
| `SOURCE_INVALID_OR_MISSING_FIXTURE` | 2 |
| `UNSUPPORTED_GRAMMAR_OR_API` | 6 |
| `STRICTER_SEMANTIC_VALIDATION` | 1 |
| `UNKNOWN_FAILURE` | 0 |

| Extension | Sources |
|---|---:|
| `.CMOT` | 158 |
| `.CMTV` | 2 |
| `.HMOT` | 3 |
| `.HMTV` | 2 |

## Significant findings

- **0 of 5** numeric-suffix examples remain rejected. They use `LL`, `U`, `ULL`, and `F`; a rejection at the suffix in a rotate example does not establish a missing rotate operator.
- **0 of 2** examples of the old nullable `Dynamic` alias remain rejected. Other original lowering paths reviewed are the `$Class` method form, untyped `New()`, and recursively parsed nested declarations. See their individual rows for the result of this run.
- **7 rejected inputs** contain the exact syntax the selfhost accepted but ignored, as documented by per-case original implementation references. Those rejections remain visible source-support differences; they do not prove lost semantics.
- The nested example only constructs its outer class, the bit-member example never accesses a named bit, the template scaffold declares no function, and the Catch(Error) example never throws. Their names and historical manifest claims should not be mistaken for stronger evidence.
- The Extern example contains an ordinary function body; it is not proof of working foreign linkage even when a compiler accepts it.
- **3 inputs** are blocked by the parent-traversal include policy; their supplied header files are not missing. **2 inputs** have unresolved plugin fixtures in the supplied layout.
- **1 input(s)** are rejected by stricter semantic validation. The reviewed pure-virtual example attempts to construct its own abstract class; this does not establish a missing pure-virtual feature.

The per-input result and diagnostic are authoritative for this run. Acceptance still does not establish bytecode assembly or execution behavior.

## Rejected inputs

| Original source | Category | Diagnosis |
|---|---|---|
| `examples/030_extern_function_decorator.CMOT` | `INTENTIONAL_NATIVE_BOUNDARY` | Extern is an explicit interpreter native boundary. This particular example decorates an ordinary function body; old selfhost discarded the decorator, so the example does not demonstrate foreign linkage. |
| `examples/079_overridable_function_decorator.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | Overridable decorates a free function at original line 3. The selfhost discarded that top-level decorator; virtual dispatch was not involved. |
| `examples/089_multiple_inheritance_metadata.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | The second base at original line 23 is rejected. The selfhost retained only the first base and skipped the remaining inheritance text; this example does not establish multiple-inheritance semantics. |
| `examples/091_pure_virtual_method.CMOT` | `STRICTER_SEMANTIC_VALIDATION` | Original line 20 constructs InterfaceItem despite its pure method at line 11. Current abstract-construction validation rejects it; the selfhost emitted construction without enforcing abstractness and the example never calls the pure method. |
| `examples/096_bit_member.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | Bit-member brace declaration at original line 8 is rejected. The selfhost skipped the brace contents and kept the ordinary Uchar field; this example does not read any named bit member. |
| `examples/103_template_function_scaffold.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | Original lines 3 to 7 are a bare Template placeholder block without a function declaration. The selfhost skipped it; the example does not instantiate or call a function template. |
| `examples/104_blend_declaration.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | The Blend declaration at original line 3 is rejected. The selfhost skipped Blend bodies; this example never uses a Blend value. |
| `examples/107_try_catch_typed.CMOT` | `UNSUPPORTED_GRAMMAR_OR_API` | Type-only Catch(Error) at original line 13 is rejected. The selfhost skipped the catch specification and emitted an untyped handler; Error is undeclared and this example never throws. |
| `examples/112_include_hmot_header.CMOT` | `INTENTIONAL_INCLUDE_POLICY` | Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExamplePoint header exists and its marked standalone check is accepted. |
| `examples/113_include_hmtv_header.CMOT` | `INTENTIONAL_INCLUDE_POLICY` | Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExampleTiny header exists and its marked standalone check is accepted. |
| `examples/114_include_template_header.CMOT` | `INTENTIONAL_INCLUDE_POLICY` | Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExampleTemplate header exists and its marked standalone check is accepted. |
| `examples/115_package_plugin_nested_name.CMOT` | `SOURCE_INVALID_OR_MISSING_FIXTURE` | Plugin Examples::Nested::Name at original line 3 has no resolvable module file in the supplied example layout or interpreted standard-library roots. The declaration of the current package does not supply a plugin fixture. |
| `examples/packages/plugins/example_plugin.CMOT` | `SOURCE_INVALID_OR_MISSING_FIXTURE` | Plugin Examples::Core at original line 2 has no resolvable matching module path. A differently located packages/core/core_package.CMOT exists and passes its standalone library check; no alias or source rewrite is fabricated. |

## Accepted inputs

Acceptance means only a successful current `--check` result. Runtime output, constructor/destructor behavior, and native compatibility are not established by this inventory.

| Original source | Mode |
|---|---|
| `examples/001_hello_world.CMOT` | executable |
| `examples/002_main_args.CMOT` | executable |
| `examples/003_line_comments.CMOT` | executable |
| `examples/004_block_comments.CMOT` | executable |
| `examples/005_source_extension_cmtv.CMTV` | executable |
| `examples/006_lowercase_cmot_extension.cmot` | executable |
| `examples/007_lowercase_cmtv_extension.cmtv` | executable |
| `examples/008_plugin_declaration.CMOT` | executable |
| `examples/009_package_declaration.CMOT` | executable |
| `examples/010_replace_macro.CMOT` | executable |
| `examples/011_boolean_type.CMOT` | executable |
| `examples/012_char_type.CMOT` | executable |
| `examples/013_char16_type.CMOT` | executable |
| `examples/014_char32_type.CMOT` | executable |
| `examples/015_signed_integer_types.CMOT` | executable |
| `examples/016_unsigned_integer_types.CMOT` | executable |
| `examples/017_floating_types.CMOT` | executable |
| `examples/018_void_pointer.CMOT` | executable |
| `examples/019_char_pointer.CMOT` | executable |
| `examples/020_fixed_char_array.CMOT` | executable |
| `examples/021_integer_array_initializer.CMOT` | executable |
| `examples/022_contains_string.CMOT` | executable |
| `examples/023_const_type.CMOT` | executable |
| `examples/024_volatile_type.CMOT` | executable |
| `examples/025_dynamic_type.CMOT` | executable |
| `examples/026_struct_keyword_type.CMOT` | executable |
| `examples/027_global_variable.CMOT` | executable |
| `examples/028_static_function_decorator.CMOT` | executable |
| `examples/029_inline_function_decorator.CMOT` | executable |
| `examples/031_addition_operator.CMOT` | executable |
| `examples/032_subtraction_operator.CMOT` | executable |
| `examples/033_multiplication_operator.CMOT` | executable |
| `examples/034_division_operator.CMOT` | executable |
| `examples/035_modulo_operator.CMOT` | executable |
| `examples/036_comparison_equal.CMOT` | executable |
| `examples/037_comparison_not_equal.CMOT` | executable |
| `examples/038_comparison_less_greater.CMOT` | executable |
| `examples/039_comparison_le_ge.CMOT` | executable |
| `examples/040_logical_and_or.CMOT` | executable |
| `examples/041_not_operator.CMOT` | executable |
| `examples/042_bitwise_and_or_xor.CMOT` | executable |
| `examples/043_bitwise_not.CMOT` | executable |
| `examples/044_left_shift.CMOT` | executable |
| `examples/045_right_shift.CMOT` | executable |
| `examples/046_right_rotate.CMOT` | executable |
| `examples/047_left_rotate.CMOT` | executable |
| `examples/048_compound_add.CMOT` | executable |
| `examples/049_compound_sub.CMOT` | executable |
| `examples/050_compound_mul.CMOT` | executable |
| `examples/051_compound_div.CMOT` | executable |
| `examples/052_increment_operator.CMOT` | executable |
| `examples/053_decrement_operator.CMOT` | executable |
| `examples/054_ternary_operator.CMOT` | executable |
| `examples/055_sizeof_operator.CMOT` | executable |
| `examples/056_c_style_cast.CMOT` | executable |
| `examples/057_address_and_pointer_deref.CMOT` | executable |
| `examples/058_if_else.CMOT` | executable |
| `examples/059_if_elif_else.CMOT` | executable |
| `examples/060_nested_if.CMOT` | executable |
| `examples/061_while_loop.CMOT` | executable |
| `examples/062_do_while_loop.CMOT` | executable |
| `examples/063_for_loop.CMOT` | executable |
| `examples/064_break_loop.CMOT` | executable |
| `examples/065_continue_loop.CMOT` | executable |
| `examples/066_switch_case_default.CMOT` | executable |
| `examples/067_return_statement.CMOT` | executable |
| `examples/068_scoped_block.CMOT` | executable |
| `examples/069_raw_c_style_expression.CMOT` | executable |
| `examples/070_loop_counter_mix.CMOT` | executable |
| `examples/071_nested_loops.CMOT` | executable |
| `examples/072_standalone_function_call.CMOT` | executable |
| `examples/073_void_function_call.CMOT` | executable |
| `examples/074_function_parameters.CMOT` | executable |
| `examples/075_default_argument_syntax.CMOT` | executable |
| `examples/076_function_pointer_keyword.CMOT` | executable |
| `examples/077_register_decorator.CMOT` | executable |
| `examples/078_tstore_decorator.CMOT` | executable |
| `examples/080_multiple_functions.CMOT` | executable |
| `examples/081_function_returns_bool_style.CMOT` | executable |
| `examples/082_class_public_field.CMOT` | executable |
| `examples/083_class_private_protected.CMOT` | executable |
| `examples/084_class_constructor.CMOT` | executable |
| `examples/085_class_destructor.CMOT` | executable |
| `examples/086_class_method.CMOT` | executable |
| `examples/087_class_method_this_arrow.CMOT` | executable |
| `examples/088_single_inheritance.CMOT` | executable |
| `examples/090_overridable_method.CMOT` | executable |
| `examples/092_nested_class.CMOT` | executable |
| `examples/093_new_delete_class_pointer.CMOT` | executable |
| `examples/094_new_delete_generic.CMOT` | executable |
| `examples/095_block_member.CMOT` | executable |
| `examples/097_out_of_class_method.CMOT` | executable |
| `examples/098_camelcase_names.CMOT` | executable |
| `examples/099_member_access_value.CMOT` | executable |
| `examples/100_member_access_pointer.CMOT` | executable |
| `examples/101_template_class.CMOT` | executable |
| `examples/102_template_multi_type.CMOT` | executable |
| `examples/105_enum_declaration.CMOT` | executable |
| `examples/106_try_catchall.CMOT` | executable |
| `examples/108_throw_keyword_scaffold.CMOT` | executable |
| `examples/109_plugswitch_os.CMOT` | executable |
| `examples/110_plugswitch_endian.CMOT` | executable |
| `examples/111_plugswitch_defined.CMOT` | executable |
| `examples/116_stdlib_stdio_print.CMOT` | executable |
| `examples/117_stdlib_stdio_println.CMOT` | executable |
| `examples/118_stdlib_cout_write.CMOT` | executable |
| `examples/119_stdlib_logging_info.CMOT` | executable |
| `examples/120_stdlib_filesystem_exists_helper.CMOT` | executable |
| `examples/121_stdlib_file_class.CMOT` | executable |
| `examples/122_stdlib_thread_class.CMOT` | executable |
| `examples/123_stdlib_net_socket_class.CMOT` | executable |
| `examples/124_stdlib_stl_vector_scaffold.CMOT` | executable |
| `examples/125_stdlib_filesystem_header.CMOT` | executable |
| `examples/126_stdlib_logging_header.CMOT` | executable |
| `examples/127_thread_local_tstore_syntax.CMOT` | executable |
| `examples/128_network_tcp_udp_raw_terms.CMOT` | executable |
| `examples/129_filesystem_path_string.CMOT` | executable |
| `examples/130_logging_error_unreachable.CMOT` | executable |
| `examples/131_target_arch_neutral.CMOT` | executable |
| `examples/132_arm_keyword_coverage.CMOT` | executable |
| `examples/133_x86_keyword_coverage.CMOT` | executable |
| `examples/134_x64_keyword_coverage.CMOT` | executable |
| `examples/135_separate_compilation_unit_a.CMOT` | executable |
| `examples/136_separate_compilation_unit_b.CMOT` | executable |
| `examples/137_plugin_package_source_shape.CMOT` | executable |
| `examples/138_sys_io_rename.CMOT` | executable |
| `examples/139_stl_vector_list_dlist.CMOT` | executable |
| `examples/140_stl_dict_hash_multi.CMOT` | executable |
| `examples/141_stl_tree_family.CMOT` | executable |
| `examples/142_algorithms_sort_search.CMOT` | executable |
| `examples/143_native_sockets_safe.CMOT` | executable |
| `examples/144_native_thread_current.CMOT` | executable |
| `examples/145_dynamic_struct_expand.CMOT` | executable |
| `examples/146_global_anywhere.CMOT` | executable |
| `examples/147_fptr_function_pointer.CMOT` | executable |
| `examples/148_overridable_pure_virtual.CMOT` | executable |
| `examples/149_threadstore_global.CMOT` | executable |
| `examples/150_debug_symbols_options.CMOT` | executable |
| `examples/151_object_stl_vector_map_tree.CMOT` | executable |
| `examples/152_object_algorithms.CMOT` | executable |
| `examples/153_object_io_streams.CMOT` | executable |
| `examples/154_object_filesystem.CMOT` | executable |
| `examples/155_object_net_socket.CMOT` | executable |
| `examples/156_object_thread_sleep.CMOT` | executable |
| `examples/157_object_string_parser.CMOT` | executable |
| `examples/158_object_wide_strings.CMOT` | executable |
| `examples/headers/ExamplePoint.HMOT` | library |
| `examples/headers/ExampleTemplate.HMOT` | library |
| `examples/headers/ExampleTiny.HMTV` | library |
| `examples/headers/Geometry.HMTV` | library |
| `examples/headers/Sys.HMOT` | library |
| `examples/packages/core/core_package.CMOT` | library |

## Reproduction and evidence

```sh
python3 tests/inventory_original_examples.py \
  --compiler bin/CMotiveBCC --jobs 4 --timeout 30
```

- Run status: `COMPLETE`.
- Input/binary identity stable during run: `true`.
- Compiler SHA-256: `3fd645ec2dad6b9a067364511f7d2eaa9948b25f535e0afa6abbb1092602888f`.
- Original ZIP SHA-256: `555e81bf59f4b99d80765d01cb7dbb35797ddd35507076297dfa1364843a8c0f`.
- Elapsed time: 1.581 seconds.
- Complete commands, source hashes, header identities, stdout/stderr, and per-input timings are recorded in `evidence/original-examples-inventory.json`.
- `evidence/original-examples-inventory-first-check.json` preserves the unclassified first run (165 checks, 141 accepted, 24 rejected) before this source review.
- `docs/ORIGINAL-LANGUAGE-BOUNDARIES.md` distinguishes real original implementation from accepted-but-ignored syntax and deliberate interpreter boundaries.
