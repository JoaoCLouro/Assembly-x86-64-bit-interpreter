import unittest
from unittest.mock import MagicMock, patch

from interpreter._src.parsing.segment_mapper import Segment_Mapper
from interpreter.exit_codes import ExitCode


class TestSegmentMapperStaticHelpers(unittest.TestCase):
    """Tests for static methods that do not require class instantiation."""

    def test_valid_variable_name(self):
        # Base cases: Standard valid names
        self.assertTrue(Segment_Mapper._valid_variable_name("buffer"))
        self.assertTrue(Segment_Mapper._valid_variable_name("_sys_call"))
        self.assertTrue(Segment_Mapper._valid_variable_name("var123"))

        # Edge cases: Invalid names (start with numbers, contain symbols)
        self.assertFalse(Segment_Mapper._valid_variable_name("123var"))
        self.assertFalse(Segment_Mapper._valid_variable_name("var-name"))
        self.assertFalse(Segment_Mapper._valid_variable_name("var name"))
        self.assertFalse(Segment_Mapper._valid_variable_name(""))

    def test_valid_variable_name_rejects_exact_reserved_keywords(self):
        # Exact size-directive keywords (case-insensitive) must be rejected,
        # since they'd otherwise collide with SIZE_DIRECTIVES token meaning.
        for keyword in ("db", "dw", "dd", "dq", "resb", "resw", "resd", "resq"):
            with self.subTest(keyword=keyword):
                self.assertFalse(Segment_Mapper._valid_variable_name(keyword))
                self.assertFalse(Segment_Mapper._valid_variable_name(keyword.upper()))
                self.assertFalse(
                    Segment_Mapper._valid_variable_name(keyword.capitalize())
                )

    def test_valid_variable_name_accepts_names_prefixed_by_reserved_keywords(self):
        # Regression guard: a name that merely STARTS WITH a reserved keyword
        # as a substring is a distinct, legitimate identifier and must NOT be
        # rejected. This previously failed because the reserved-keyword check
        # used an unanchored re.match instead of re.fullmatch, so e.g. "dw"
        # matched as a prefix of "dword_counter" and wrongly rejected it.
        valid_names = [
            "dword_counter",
            "resbuffer",
            "ddata",
            "dqword_val",
            "db_index",
            "resq_total",
            "dwarf",
        ]
        for name in valid_names:
            with self.subTest(name=name):
                self.assertTrue(Segment_Mapper._valid_variable_name(name))

    def test_valid_variable_name_reserved_keyword_with_colon_suffix(self):
        # Label declarations often carry a trailing ':' (e.g. "db:") which
        # _valid_variable_name strips before checking; the reserved-keyword
        # rejection must still apply after stripping.
        self.assertFalse(Segment_Mapper._valid_variable_name("db:"))
        self.assertFalse(Segment_Mapper._valid_variable_name("resq:"))
        self.assertTrue(Segment_Mapper._valid_variable_name("dword_counter:"))

    def test_is_numeric(self):
        # Base cases: Decimals and Hex
        self.assertTrue(Segment_Mapper._is_numeric("1024"))
        self.assertTrue(Segment_Mapper._is_numeric("-256"))
        self.assertTrue(Segment_Mapper._is_numeric("0xFF"))
        self.assertTrue(Segment_Mapper._is_numeric("0xff"))

        # Edge cases: Invalid formats
        self.assertFalse(Segment_Mapper._is_numeric("0xGG"))
        self.assertFalse(Segment_Mapper._is_numeric("10.5"))
        self.assertFalse(Segment_Mapper._is_numeric("NaN"))

        # Edge case based on current implementation: suffix 'h' is not handled by standard int()
        self.assertFalse(Segment_Mapper._is_numeric("10h"))

    def test_is_valid_value(self):
        # Base cases: Numeric and valid strings
        self.assertTrue(Segment_Mapper._is_valid_value("0x10"))
        self.assertTrue(Segment_Mapper._is_valid_value("'A'"))
        self.assertTrue(Segment_Mapper._is_valid_value('"Hello World"'))

        # Edge cases: Missing quotes or strings that are too short based on the len(val) >= 3 rule
        self.assertFalse(Segment_Mapper._is_valid_value("Hello"))
        self.assertFalse(
            Segment_Mapper._is_valid_value("''")
        )  # Length is 2, fails >= 3 check
        self.assertFalse(
            Segment_Mapper._is_valid_value('""')
        )  # Length is 2, fails >= 3 check

    def test_valid_size_specifier(self):
        # Base cases: Initialized data sizes
        self.assertTrue(Segment_Mapper._valid_size_specifier("db", "data"))
        self.assertTrue(Segment_Mapper._valid_size_specifier("dq", "rodata"))

        # Base cases: Uninitialized BSS sizes
        self.assertTrue(Segment_Mapper._valid_size_specifier("resb", "bss"))
        self.assertTrue(Segment_Mapper._valid_size_specifier("resq", "bss"))

        # Edge cases: Mismatched sections and invalid directives
        self.assertFalse(Segment_Mapper._valid_size_specifier("resb", "data"))
        self.assertFalse(Segment_Mapper._valid_size_specifier("db", "bss"))
        self.assertFalse(Segment_Mapper._valid_size_specifier("invalid_size", "data"))

    def test_has_size_calculation(self):
        self.assertTrue(Segment_Mapper._has_size_calculation(["equ", "$-msg"]))
        self.assertFalse(Segment_Mapper._has_size_calculation(["equ", "10"]))


class TestSegmentMapperValidation(unittest.TestCase):
    """Tests for format validation requiring a mocked class instance to bypass I/O."""

    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def setUp(self, mock_init):
        self.mapper = Segment_Mapper("dummy.asm")
        # Setup baseline state manually to safely populate uninitialized slotted variables
        self.mapper.data_segment = {}
        self.mapper.rodata_segment = {}
        self.mapper.bss_segment = {}
        self.mapper.constants = {}

    @patch("builtins.print")
    def test_bss_format_validation(self, mock_print):
        # Base case: Valid BSS declaration (label, specifier, count)
        self.assertTrue(
            self.mapper.bss_format_validation(["my_buffer", "resb", "64"], 10)
        )

        # Edge case: Label already in use
        self.mapper.bss_segment["my_buffer"] = {}
        self.assertFalse(
            self.mapper.bss_format_validation(["my_buffer", "resb", "64"], 11)
        )

        # Edge case: Invalid length (missing count)
        self.assertFalse(self.mapper.bss_format_validation(["my_buffer", "resb"], 12))

        # Edge case: Invalid specifier for BSS
        self.assertFalse(self.mapper.bss_format_validation(["new_var", "db", "64"], 13))

    @patch("builtins.print")
    @patch.object(Segment_Mapper, "is_constant", return_value=False)
    def test_data_format_validation(self, mock_is_constant, mock_print):
        # Base case: Standard data declaration
        self.assertTrue(
            self.mapper._data_format_validation(["msg", "db", '"Hello"'], 1, ".data")
        )

        # Lines using 'times' are routed away from basic data format checking rules
        self.assertFalse(
            self.mapper._data_format_validation(
                ["arr", "times", "10", "dd", "0"], 2, ".data"
            )
        )

        # Edge case: Invalid values
        self.assertFalse(
            self.mapper._data_format_validation(
                ["invalid_val", "db", "NoQuotes"], 3, ".data"
            )
        )

    def test_data_format_validation_accepts_known_constant(self):
        self.mapper.constants["C"] = {"line": 0, "value": 5}
        self.assertTrue(
            self.mapper._data_format_validation(["x", "db", "C"], 1, ".data")
        )

    def test_load_single_data_resolves_constant_initializer(self):
        self.mapper.memory = MagicMock()
        self.mapper.constants["C"] = {"line": 0, "value": 5}
        self.mapper._load_single_data(["x", "db", "C"], "data", 0x600000)
        self.mapper.memory.write_bytes.assert_called_once_with(0x600000, b"\x05", 1)

    def test_load_multiple_data_resolves_constant_initializer(self):
        self.mapper.memory = MagicMock()
        self.mapper.constants["C"] = {"line": 0, "value": 5}
        tokens = ["vals", "db", "C", "7"]
        self.mapper._load_multiple_data(tokens, "data", 0x600000, raw_line=tokens)
        self.assertEqual(
            self.mapper.memory.write_bytes.call_args_list,
            [
                unittest.mock.call(0x600000, b"\x05", 1),
                unittest.mock.call(0x600001, b"\x07", 1),
            ],
        )

    @patch.object(Segment_Mapper, "is_constant", return_value=False)
    def test_timed_data_validation(self, mock_is_constant):
        # Base case: Valid label token (no colon) matching target data section rules
        line = ["buffer", "times", "100", "db", "0"]
        self.assertTrue(self.mapper.timed_data_validation(line, "data", "times"))

        # Edge case: Times count is not numeric or a known constant
        bad_line = ["buffer", "times", "'A'", "db", "0"]
        self.assertFalse(self.mapper.timed_data_validation(bad_line, "data", "times"))

    @patch("builtins.print")
    def test_valid_size_calculation(self, mock_print):
        # Base case: valid calculation referencing an existing label
        self.mapper.data_segment["my_string"] = {"size": 10}
        self.assertTrue(
            self.mapper.valid_size_calculation(["my_len", "equ", "$-my_string"], 5)
        )

        # Edge case: Referencing a label that doesn't exist
        self.assertFalse(
            self.mapper.valid_size_calculation(["my_len", "equ", "$-missing_label"], 6)
        )

        # Edge case: Malformed equation string
        self.assertFalse(
            self.mapper.valid_size_calculation(["my_len", "equ", "$+my_string"], 7)
        )


class TestSegmentMapperStackAndLogic(unittest.TestCase):
    """Tests for pointer arithmetic, stack logic, and exceptions."""

    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def setUp(self, mock_init):
        self.mapper = Segment_Mapper("dummy.asm")
        self.mapper.registers = MagicMock()
        self.mapper.memory = MagicMock()

    def test_check_stack_limit(self):
        # Base case: RSP is safely above the limit
        try:
            self.mapper.check_stack_limit(
                rsp=0x7FFFFFFF0000, stack_limit=0x7FFF00000000
            )
        except OverflowError:
            self.fail("check_stack_limit raised OverflowError unexpectedly.")

        # Edge case: RSP drops below the limit (Stack Overflow)
        with self.assertRaises(OverflowError) as context:
            self.mapper.check_stack_limit(
                rsp=0x7FFE00000000, stack_limit=0x7FFF00000000
            )

        self.assertIn("Stack overflow", str(context.exception))

    @patch("sys.exit")
    @patch("builtins.print")
    @patch.object(Segment_Mapper, "check_stack_limit")
    def test_align_stack_misaligned(self, mock_check, mock_print, mock_exit):
        # Setup a misaligned stack pointer (e.g., ends in 0x8 instead of 0x0)
        self.mapper.registers.read_reg.return_value = 0x7FFFFFFFE008  # type: ignore #tyo

        self.mapper.align_stack(self.mapper.memory, stack_limit=0x7FFF00000000)

        # Aligned RSP target = 0x7fffffffe000
        self.mapper.memory.push.assert_called_once_with((0).to_bytes(8, "little"))  # type: ignore #tyo

    def test_push_arguments(self):
        self.mapper.registers.read_reg.side_effect = [
            0x100,
            0x90,
        ]  # Dummy addresses for RSP    # type: ignore #tyo

        argv = ["arg1", "arg2"]
        addresses = self.mapper.push_arguments(argv)

        arg2_expected = b"arg2\x00".ljust(8, b"\x00")
        arg1_expected = b"arg1\x00".ljust(8, b"\x00")

        self.mapper.memory.push.assert_any_call(arg2_expected)  # type: ignore #tyo
        self.mapper.memory.push.assert_any_call(arg1_expected)  # type: ignore #tyo

        self.assertEqual(addresses, [0x100, 0x90])


class TestSegmentMapperParsingAndTokenization(unittest.TestCase):
    """Tests complex regex tokenization, layout splitting, and program loading behavior."""

    @patch("interpreter._src.helpers.storage.Storage.save_file")
    @patch("interpreter._src.helpers.storage.Storage.load_file_lines")
    @patch(
        "interpreter._src.helpers.storage.Storage.convert_to_json",
        return_value="dummy.json",
    )
    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def test_load_program_tokenization_edge_cases(
        self, mock_init, mock_conv, mock_load, mock_save
    ):
        mapper = Segment_Mapper("dummy.asm")

        mock_load.return_value = [
            "label: mov rax, 0x1A4 ; inline comment here",
            "db 'string with spaces', 0, 10b",
            "    ; only a comment line",
            "valh: dq 7Ch, 0b1101, -45d",
            'msg: db "a;b" ; trailing comment',
            "smsg: db 'x;y'",
        ]

        mapper._load_program("dummy.asm")

        # Assertions updated to match actual tokenizer layout outputs
        self.assertEqual(mapper.memory_list[0], ["label:", "mov", "rax", "0x1A4"])
        self.assertEqual(
            mapper.memory_list[1], ["db", "'string with spaces'", "0", "10b"]
        )
        self.assertEqual(mapper.memory_list[2], [])
        self.assertEqual(
            mapper.memory_list[3], ["valh:", "dq", "7Ch", "0b1101", "-45d"]
        )
        self.assertEqual(mapper.memory_list[4], ["msg:", "db", '"a;b"'])
        self.assertEqual(mapper.memory_list[5], ["smsg:", "db", "'x;y'"])


class TestSegmentMapperTextAndLabelDiscovery(unittest.TestCase):
    """Tests text section tracking, start labels, and duplicate identifier catches."""

    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def setUp(self, mock_init):
        self.mapper = Segment_Mapper("dummy.asm")
        # Removed `self.mapper.VALID_START = "_start"` to prevent breaking __slots__.
        # The mapper reads VALID_START natively from imports.
        self.mapper.labels = {}
        self.mapper.memory_list = []

    def test_find_start_return_codes(self):
        # Uses '_start' natively as expected by pattern matching helpers
        self.assertEqual(self.mapper.find_start(["global", "_start"], None), 0)
        self.assertEqual(self.mapper.find_start(["global", "other_func"], None), -2)
        self.assertEqual(
            self.mapper.find_start(["global", "_start", "extra_token"], None), -10
        )
        self.assertEqual(self.mapper.find_start(["mov", "rax", "rbx"], None), -1)

    def test_skip_to_star_syntax_error_raised(self):
        self.mapper.memory_list = [["section", ".text"], ["mov", "rax", "1"]]
        with self.assertRaises(SyntaxError):
            self.mapper.skip_to_star()

    @patch("sys.exit")
    @patch("builtins.print")
    def test_fetch_labels_duplicate_catcher(self, mock_print, mock_exit):
        self.mapper.memory_list = [["loop_start:"], ["end_label:"]]
        self.mapper.fetch_labels(0)
        # Labels are stored WITHOUT the trailing colon (stripped), consistent
        # with how the duplicate-check lookup strips it before comparing.
        self.assertIn("loop_start", self.mapper.labels)
        self.assertIn("end_label", self.mapper.labels)

        self.mapper.labels = {"duplicate_label": 0}
        self.mapper.memory_list = [["duplicate_label:"]]
        self.mapper.fetch_labels(0)
        mock_exit.assert_called_once_with(ExitCode.DUPLICATE_LABEL)

    def test_fetch_labels_stores_valid_label_with_correct_line_index(self):
        # Regression guard: fetch_labels previously nested the
        # self.labels[...] assignment inside the "invalid name" elif branch,
        # so a syntactically valid, non-duplicate label was silently never
        # recorded in self.labels at all (the dict stayed empty). This must
        # now actually populate self.labels, keyed by the label's line index.
        self.mapper.memory_list = [["mov", "rax", "rbx"], ["my_func:"], ["ret"]]

        self.mapper.fetch_labels(0)

        self.assertEqual(self.mapper.labels, {"my_func": 1})

    @patch("sys.exit")
    @patch("builtins.print")
    def test_fetch_labels_rejects_reserved_keyword_as_label(
        self, mock_print, mock_exit
    ):
        # A label using a reserved size-directive keyword (e.g. "db:") must
        # be rejected via ExitCode.RESERVED_KEYWORD_VIOLATION, and must NOT
        # be added to self.labels.
        self.mapper.memory_list = [["db:"]]

        self.mapper.fetch_labels(0)

        mock_exit.assert_called_once_with(ExitCode.RESERVED_KEYWORD_VIOLATION)
        self.assertNotIn("db", self.mapper.labels)


class TestSegmentMapperMemoryWritingAndConstants(unittest.TestCase):
    """Tests variable packing limits, sizing shortcuts, and text-constant switches."""

    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def setUp(self, mock_init):
        self.mapper = Segment_Mapper("dummy.asm")
        # Initialize dictionary slots left unpopulated by mocked __init__
        self.mapper.data_segment = {}
        self.mapper.rodata_segment = {}
        self.mapper.bss_segment = {}
        self.mapper.constants = {}

    def test_get_constant_value_extraction(self):
        self.assertEqual(self.mapper.get_constant_value("550"), 550)
        self.assertEqual(self.mapper.get_constant_value("'A'"), "A")
        self.assertEqual(self.mapper.get_constant_value('"Path"'), "Path")

    def test_write_section_to_memory_datatypes(self):
        mock_mem = MagicMock()

        Segment_Mapper._write_section_to_memory(
            mock_mem,
            times=1,
            specifier=4,
            addresses=[0x10],
            current_rip=0x10,
            value="256",
        )
        mock_mem.write_bytes.assert_called_with(0x10, b"\x00\x01\x00\x00", 4)

        Segment_Mapper._write_section_to_memory(
            mock_mem,
            times=1,
            specifier=2,
            addresses=[0x20],
            current_rip=0x20,
            value="-1",
        )
        mock_mem.write_bytes.assert_called_with(0x20, b"\xff\xff", 2)

        Segment_Mapper._write_section_to_memory(
            mock_mem,
            times=1,
            specifier=2,
            addresses=[0x30],
            current_rip=0x30,
            value="XY",
        )
        mock_mem.write_bytes.assert_called_with(0x30, b"XY", 2)

    def test_write_section_to_memory_rejects_out_of_range_values(self):
        mock_mem = MagicMock()
        for value, specifier in [("-129", 1), ("256", 1), ("4294967296", 4)]:
            with (
                self.subTest(value=value, specifier=specifier),
                self.assertRaises(ValueError),
            ):
                Segment_Mapper._write_section_to_memory(
                    mock_mem,
                    times=1,
                    specifier=specifier,
                    addresses=[0x10],
                    current_rip=0x10,
                    value=value,
                )
        mock_mem.write_bytes.assert_not_called()

    def test_write_section_to_memory_rejects_oversized_string(self):
        mock_mem = MagicMock()
        with self.assertRaises(ValueError):
            Segment_Mapper._write_section_to_memory(
                mock_mem,
                times=1,
                specifier=2,
                addresses=[0x10],
                current_rip=0x10,
                value="abc",
            )

    def test_validated_allocation_size_rejects_non_positive_and_huge_counts(self):
        with self.assertRaises(ValueError):
            Segment_Mapper._validated_allocation_size(-4, 1)
        with self.assertRaises(ValueError):
            Segment_Mapper._validated_allocation_size(0, 1)
        with self.assertRaises(ValueError):
            Segment_Mapper._validated_allocation_size(
                Segment_Mapper.MAX_SECTION_BYTES + 1, 1
            )
        self.assertEqual(Segment_Mapper._validated_allocation_size(4, 2), 8)

    @patch("sys.exit")
    @patch("builtins.print")
    def test_load_c_constant_handling(self, mock_print, mock_exit):
        self.mapper.load_c_constant(["#define", "MAX_SIZE", "128"], index=1)
        self.assertIn("MAX_SIZE", self.mapper.constants)
        self.assertEqual(self.mapper.constants["MAX_SIZE"]["value"], 128)

        # Triggering validation failure via malformed declaration value to check correct exit code behavior cleanly
        self.mapper.load_c_constant(
            ["#define", "BROKEN_VAL", "MalformedValue!!"], index=2
        )
        mock_exit.assert_called_with(ExitCode.CONSTANT_DECLARATION_ERROR)


class TestSegmentMapperStackIsolationBoundary(unittest.TestCase):
    """Deep layout verification checks for edge argument layouts on the simulated runtime stack."""

    @patch.object(Segment_Mapper, "align_stack")
    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def test_initialize_stack_with_empty_arguments(self, mock_init, mock_align):
        mapper = Segment_Mapper("dummy.asm")
        mapper.registers = MagicMock()
        mapper.memory = MagicMock()

        mapper._initialize_stack(
            argvcount=0, argv=None, memory=mapper.memory, stack_limit=0x1000
        )

        from unittest.mock import call

        zero = (0).to_bytes(8, "little")
        self.assertEqual(
            mapper.memory.push.call_args_list,
            [call(zero), call(zero), call(zero)],
        )


class TestEquParsingAndExecution(unittest.TestCase):
    """Tests for EQU directive detection, validation, value extraction, storage, and section integration."""

    @patch.object(Segment_Mapper, "__init__", return_value=None)
    def setUp(self, mock_init):
        self.mapper = Segment_Mapper("dummy.asm")
        self.mapper.data_segment = {}
        self.mapper.rodata_segment = {}
        self.mapper.bss_segment = {}
        self.mapper.constants = {}
        self.mapper.labels = {}
        self.mapper.memory_list = []
        self.mapper.memory = MagicMock()
        self.mapper.rip = 0

    # --- Detection (_is_constant_declaration) ---

    def test_is_constant_declaration_accepts_equ_variants_and_define(self):
        cases = [
            ["MAX", "equ", "10"],
            ["MAX", "EQU", "10"],
            ["MAX", "Equ", "10"],
            ["MAX", "eQu", "10"],
            ["MAX", "equ:", "10"],
            ["MAX:", "equ", "10"],
            ["#define", "MAX", "10"],
        ]
        for line in cases:
            with self.subTest(line=line):
                self.assertTrue(Segment_Mapper._is_constant_declaration(line))

    def test_is_constant_declaration_empty_line(self):
        self.assertFalse(Segment_Mapper._is_constant_declaration([]))

    def test_is_constant_declaration_rejects_non_equ_lines(self):
        cases = [
            ["mov", "rax", "1"],
            ["msg:", "db", '"hello"'],
            ["equ:", "db", "1"],
            ["msg", "db", "equ"],
        ]
        for line in cases:
            with self.subTest(line=line):
                self.assertFalse(Segment_Mapper._is_constant_declaration(line))

    # --- Size calculation detection (_has_size_calculation) ---

    def test_has_size_calculation_ignores_dollar_inside_string_literal(self):
        self.assertTrue(Segment_Mapper._has_size_calculation(["LEN", "equ", "$-msg"]))
        self.assertFalse(Segment_Mapper._has_size_calculation(["LEN", "equ", "10"]))
        self.assertFalse(
            Segment_Mapper._has_size_calculation(["PRICE", "equ", '"$100"'])
        )
        self.assertFalse(Segment_Mapper._has_size_calculation(["SYM", "equ", "'$'"]))

    # --- Common validation (common_constant_declaration_validation) ---

    @patch("builtins.print")
    def test_common_validation_length_and_name_rules(self, mock_print):
        self.assertTrue(
            self.mapper.common_constant_declaration_validation(
                ["MAX", "equ", "10"], "MAX", 1
            )
        )
        # Wrong token counts (including spaced "$ - msg")
        for line in (
            ["MAX", "equ"],
            ["MAX", "equ", "10", "extra"],
            ["LEN", "equ", "$", "-", "msg"],
        ):
            with self.subTest(line=line):
                self.assertFalse(
                    self.mapper.common_constant_declaration_validation(line, line[0], 2)
                )
        # Invalid identifiers
        for bad_name in ("1MAX", "bad-name", "", "db", "resq"):
            with self.subTest(bad_name=bad_name):
                self.assertFalse(
                    self.mapper.common_constant_declaration_validation(
                        [bad_name, "equ", "10"], bad_name, 3
                    )
                )

    @patch("builtins.print")
    def test_common_validation_rejects_name_already_in_use(self, mock_print):
        self.mapper.data_segment["d_sym"] = {"size": 4, "addresses": []}
        self.mapper.rodata_segment["r_sym"] = {"size": 4, "addresses": []}
        self.mapper.bss_segment["b_sym"] = {"size": 4, "addresses": []}
        self.mapper.constants["c_sym"] = {"line": 0, "value": 1}

        for name in ("d_sym", "r_sym", "b_sym", "c_sym"):
            with self.subTest(name=name):
                self.assertFalse(
                    self.mapper.common_constant_declaration_validation(
                        [name, "equ", "1"], name, 4
                    )
                )

    # --- EQU syntax validation (is_valid_constant_declaration) ---

    @patch("builtins.print")
    def test_is_valid_constant_declaration_accepts_valid_values(self, mock_print):
        self.mapper.data_segment["msg"] = {"size": 5, "addresses": []}
        self.mapper.rodata_segment["banner"] = {"size": 12, "addresses": []}

        valid_lines = [
            ["DEC", "equ", "42"],
            ["ZERO", "EQU", "0"],
            ["NEG", "Equ", "-7"],
            ["COLON_KW", "equ:", "9"],
            ["HEX", "equ", "0x10"],
            ["HEX_UP", "equ", "0XFF"],
            ["CHAR", "equ", "'A'"],
            ["STR", "equ", '"hello"'],
            ["DATA_LEN", "equ", "$-msg"],
            ["RODATA_LEN", "EQU", "$-banner"],
        ]
        for line in valid_lines:
            with self.subTest(line=line):
                self.assertTrue(self.mapper.is_valid_constant_declaration(line, 1))

    @patch("builtins.print")
    def test_is_valid_constant_declaration_accepts_dollar_in_string(self, mock_print):
        self.assertTrue(
            self.mapper.is_valid_constant_declaration(["PRICE", "equ", '"$100"'], 1)
        )
        self.assertTrue(
            self.mapper.is_valid_constant_declaration(["SYM", "equ", "'$'"], 2)
        )

    @patch("builtins.print")
    def test_is_valid_constant_declaration_rejects_invalid_lines(self, mock_print):
        self.mapper.bss_segment["buf"] = {"size": 8, "addresses": []}

        invalid_lines = [
            ["A", "db", "10"],  # wrong directive
            ["A", "equ"],  # missing value
            ["A", "equ", "10", "20"],  # extra token
            ["A", "equ", "$", "-", "buf"],  # spaces around '-'
            ["A", "equ", "bare_word"],  # unquoted non-numeric
            ["A", "equ", "''"],  # empty char literal
            ["A", "equ", '""'],  # empty string literal
            ["A", "equ", "0xGG"],  # invalid hex
            ["A", "equ", "$+buf"],  # invalid operator
            ["A", "equ", "$-"],  # missing label
            ["A", "equ", "$-missing"],  # undefined label
            ["A", "equ", "$-buf"],  # .bss label not allowed
        ]
        for line in invalid_lines:
            with self.subTest(line=line):
                self.assertFalse(self.mapper.is_valid_constant_declaration(line, 1))

    # --- Size calculation validation (valid_size_calculation) ---

    @patch("builtins.print")
    def test_valid_size_calculation_data_rodata_and_errors(self, mock_print):
        self.mapper.data_segment["d_msg"] = {"size": 6, "addresses": []}
        self.mapper.rodata_segment["r_msg"] = {"size": 9, "addresses": []}
        self.mapper.bss_segment["b_buf"] = {"size": 16, "addresses": []}

        self.assertTrue(self.mapper.valid_size_calculation(["L1", "equ", "$-d_msg"], 1))
        self.assertTrue(self.mapper.valid_size_calculation(["L2", "equ", "$-r_msg"], 2))

        for expr in ("$-b_buf", "$-unknown", "$+d_msg", "$-", "d_msg", "$-d_msg-1"):
            with self.subTest(expr=expr):
                self.assertFalse(
                    self.mapper.valid_size_calculation(["LX", "equ", expr], 3)
                )

    # --- Value extraction (get_constant_value / get_size_constant_value) ---

    def test_get_constant_value_formats(self):
        self.assertEqual(self.mapper.get_constant_value("0"), 0)
        self.assertEqual(self.mapper.get_constant_value("550"), 550)
        self.assertEqual(self.mapper.get_constant_value("-12"), -12)
        self.assertEqual(self.mapper.get_constant_value("'A'"), "A")
        self.assertEqual(self.mapper.get_constant_value('"hello"'), "hello")

    def test_get_constant_value_hex(self):
        self.assertEqual(self.mapper.get_constant_value("0x10"), 16)
        self.assertEqual(self.mapper.get_constant_value("0XFF"), 255)

    def test_get_size_constant_value(self):
        self.mapper.data_segment["d_msg"] = {"size": 11, "addresses": []}
        self.mapper.rodata_segment["r_msg"] = {"size": 4, "addresses": []}
        self.assertEqual(self.mapper.get_size_constant_value("d_msg", 1, "L1"), 11)
        self.assertEqual(self.mapper.get_size_constant_value("r_msg", 2, "L2"), 4)

    # --- End-to-end _load_constant ---

    def test_load_constant_stores_literal_equ_values(self):
        self.mapper._load_constant(["DEC", "equ", "42"], 3)
        self.mapper._load_constant(["NEG", "EQU", "-5"], 4)
        self.mapper._load_constant(["STR", "equ", '"abc"'], 5)
        self.mapper._load_constant(["CH", "equ", "'Z'"], 6)

        self.assertEqual(self.mapper.constants["DEC"], {"line": 3, "value": 42})
        self.assertEqual(self.mapper.constants["NEG"], {"line": 4, "value": -5})
        self.assertEqual(self.mapper.constants["STR"], {"line": 5, "value": "abc"})
        self.assertEqual(self.mapper.constants["CH"], {"line": 6, "value": "Z"})

    def test_load_constant_stores_hex_equ_as_int(self):
        self.mapper._load_constant(["FLAGS", "equ", "0x10"], 7)
        self.assertEqual(self.mapper.constants["FLAGS"], {"line": 7, "value": 16})

    def test_load_constant_stores_size_calculation_from_data_and_rodata(self):
        self.mapper.data_segment["my_string"] = {"size": 10, "addresses": []}
        self.mapper.rodata_segment["banner"] = {"size": 5, "addresses": []}

        self.mapper._load_constant(["my_len", "equ", "$-my_string"], 5)
        self.mapper._load_constant(["banner_len", "EQU", "$-banner"], 6)

        self.assertEqual(self.mapper.constants["my_len"], {"line": 5, "value": 10})
        self.assertEqual(self.mapper.constants["banner_len"], {"line": 6, "value": 5})

    def test_load_constant_strips_trailing_colon_on_name(self):
        self.mapper._load_constant(["my_const:", "equ", "7"], 2)
        self.assertIn("my_const", self.mapper.constants)
        self.assertEqual(self.mapper.constants["my_const"], {"line": 2, "value": 7})

    def test_load_constant_delegates_define_to_load_c_constant(self):
        # Patch on the class, not the instance, because Segment_Mapper uses __slots__
        with patch.object(type(self.mapper), "load_c_constant") as mock_load:
            self.mapper._load_constant(["#define", "MAX_SIZE", "128"], 1)
            mock_load.assert_called_once_with(["#define", "MAX_SIZE", "128"], 1)
        self.assertEqual(self.mapper.constants, {})

    @patch("builtins.print")
    @patch("sys.exit", side_effect=SystemExit(ExitCode.CONSTANT_DECLARATION_ERROR))
    def test_load_constant_exits_on_invalid_equ_without_storing(
        self, mock_exit, mock_print
    ):
        invalid_lines = [
            ["BAD", "equ", "unquoted"],
            ["BAD", "equ", "$-missing"],
            ["BAD", "equ"],
        ]
        for line in invalid_lines:
            with self.subTest(line=line):
                with self.assertRaises(SystemExit) as cm:
                    self.mapper._load_constant(line, 9)
                self.assertEqual(cm.exception.code, ExitCode.CONSTANT_DECLARATION_ERROR)
                mock_exit.assert_called_with(ExitCode.CONSTANT_DECLARATION_ERROR)
        self.assertEqual(self.mapper.constants, {})

    @patch("builtins.print")
    @patch("sys.exit", side_effect=SystemExit(ExitCode.CONSTANT_DECLARATION_ERROR))
    def test_load_constant_exits_on_duplicate_equ(self, mock_exit, mock_print):
        self.mapper._load_constant(["DUP", "equ", "1"], 1)
        with self.assertRaises(SystemExit) as cm:
            self.mapper._load_constant(["DUP", "equ", "2"], 2)
        self.assertEqual(cm.exception.code, ExitCode.CONSTANT_DECLARATION_ERROR)
        self.assertEqual(self.mapper.constants["DUP"], {"line": 1, "value": 1})

    # --- Section integration (_parse_section / _load_data / fetch_labels) ---

    def test_parse_section_does_not_reprocess_equ_inside_data(self):
        self.mapper.memory_list = [
            ["section", ".data"],
            ["msg:", "db", '"hi"'],
            ["MAX", "equ", "10"],
            ["section", ".text"],
        ]
        self.mapper.rip = 3

        self.mapper._parse_section()

        self.assertEqual(self.mapper.constants["MAX"], {"line": 2, "value": 10})

    def test_parse_section_loads_data_sections_after_text(self):
        self.mapper.memory_list = [
            ["section", ".text"],
            ["_start:"],
            ["mov", "rax", "1"],
            ["section", ".data"],
            ["val:", "dq", "42"],
            ["section", ".bss"],
            ["buf:", "resb", "4"],
        ]

        self.mapper._parse_section()

        self.assertIn("val", self.mapper.data_segment)
        self.assertIn("buf", self.mapper.bss_segment)
        self.assertEqual(
            self.mapper.data_segment["val"]["addresses"],
            list(range(0x600000, 0x600008)),
        )
        self.assertEqual(
            self.mapper.bss_segment["buf"]["addresses"],
            [0x700000, 0x700001, 0x700002, 0x700003],
        )

    def test_parse_section_continues_addresses_across_repeated_sections(self):
        self.mapper.memory_list = [
            ["section", ".data"],
            ["first:", "db", "1"],
            ["section", ".text"],
            ["section", ".data"],
            ["second:", "db", "2"],
        ]

        self.mapper._parse_section()

        self.assertEqual(self.mapper.data_segment["first"]["addresses"], [0x600000])
        self.assertEqual(self.mapper.data_segment["second"]["addresses"], [0x600001])

    def test_parse_section_loads_standalone_equ_and_skips_empty_lines(self):
        self.mapper.memory_list = [
            [],
            ["COUNT", "equ", "3"],
            ["section", ".text"],
        ]
        self.mapper.rip = 2

        self.mapper._parse_section()

        self.assertEqual(self.mapper.constants["COUNT"], {"line": 1, "value": 3})

    def test_fetch_labels_handles_empty_lines_and_equ_in_text(self):
        self.mapper.memory_list = [
            [],
            ["STEP", "equ", "4"],
            [],
            ["loop:"],
            ["ret"],
        ]

        self.mapper.fetch_labels(0)

        self.assertEqual(self.mapper.constants["STEP"], {"line": 1, "value": 4})
        self.assertEqual(self.mapper.labels, {"loop": 3})


if __name__ == "__main__":
    unittest.main()
