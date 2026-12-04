# ==============================================================================
# micro-lisp: A Minimal Lisp Interpreter in AWK
# ==============================================================================
# Implements:
# - Lexer & S-expression parser with cons-cell lists
# - Quote syntactic sugar ('x -> (quote x))
# - Lexical environments and closures (lambda, lexical binding, set!)
# - Builtin primitives (+, -, *, /, modulo, <, >, <=, >=, =, cons, car, cdr,
#   null?, pair?, list, length, print, display, newline)
# - Special forms: quote, if, cond, define, lambda, set!, begin
# ==============================================================================

function init_lisp() {
    # Node types
    TYPE_NIL = 1
    TYPE_NUM = 2
    TYPE_STR = 3
    TYPE_SYM = 4
    TYPE_PAIR = 5
    TYPE_PRIM = 6
    TYPE_CLOSURE = 7

    node_count = 0
    NODE_NIL = new_node(TYPE_NIL, "")

    env_count = 0
    GLOBAL_ENV = new_env(0)

    # Initialize standard library in GLOBAL_ENV
    init_builtins()
}

function new_node(type, val,    id) {
    id = ++node_count
    node_type[id] = type
    node_val[id] = val
    car_node[id] = 0
    cdr_node[id] = 0
    closure_params[id] = 0
    closure_body[id] = 0
    closure_env[id] = 0
    return id
}

function cons(a, b,    id) {
    id = ++node_count
    node_type[id] = TYPE_PAIR
    node_val[id] = ""
    car_node[id] = a
    cdr_node[id] = b
    return id
}

function new_env(parent,    eid) {
    eid = ++env_count
    env_parent[eid] = parent
    return eid
}

function env_bind(eid, sym, val) {
    env_table[eid, sym] = val
}

function env_find(eid, sym) {
    while (eid > 0) {
        if ((eid, sym) in env_table) return eid
        eid = env_parent[eid]
    }
    return 0
}

function env_get(eid, sym,    found) {
    found = env_find(eid, sym)
    if (found > 0) {
        return env_table[found, sym]
    }
    print "Error: Unbound symbol: '" sym "'" > "/dev/stderr"
    return NODE_NIL
}

function env_set(eid, sym, val,    found) {
    found = env_find(eid, sym)
    if (found > 0) {
        env_table[found, sym] = val
        return val
    }
    print "Error: Cannot set! unbound symbol: '" sym "'" > "/dev/stderr"
    return NODE_NIL
}

function init_builtins() {
    # Boolean constants
    env_bind(GLOBAL_ENV, "#t", new_node(TYPE_SYM, "#t"))
    env_bind(GLOBAL_ENV, "#f", new_node(TYPE_SYM, "#f"))
    env_bind(GLOBAL_ENV, "nil", NODE_NIL)

    # Register primitives
    reg_prim("+")
    reg_prim("-")
    reg_prim("*")
    reg_prim("/")
    reg_prim("modulo")
    reg_prim("<")
    reg_prim(">")
    reg_prim("<=")
    reg_prim(">=")
    reg_prim("=")
    reg_prim("not")
    reg_prim("cons")
    reg_prim("car")
    reg_prim("cdr")
    reg_prim("null?")
    reg_prim("pair?")
    reg_prim("list")
    reg_prim("length")
    reg_prim("print")
    reg_prim("display")
    reg_prim("newline")
}

function reg_prim(name,    p) {
    p = new_node(TYPE_PRIM, name)
    env_bind(GLOBAL_ENV, name, p)
}

# ==============================================================================
# Tokenizer
# ==============================================================================

function tokenize_str(src,    len, i, ch, start, in_str, str_accum, num_toks) {
    num_toks = 0
    len = length(src)
    i = 1

    while (i <= len) {
        ch = substr(src, i, 1)

        # Whitespace
        if (ch ~ /[ \t\r\n]/) {
            i++
            continue
        }

        # Comments (; to newline)
        if (ch == ";") {
            while (i <= len && substr(src, i, 1) != "\n") {
                i++
            }
            continue
        }

        # Single-char tokens
        if (ch == "(" || ch == ")" || ch == "'") {
            tokens[++num_toks] = ch
            i++
            continue
        }

        # String literals: "..."
        if (ch == "\"") {
            i++
            str_accum = ""
            while (i <= len) {
                ch = substr(src, i, 1)
                if (ch == "\\") {
                    i++
                    if (i <= len) {
                        ch = substr(src, i, 1)
                        if (ch == "n") str_accum = str_accum "\n"
                        else if (ch == "t") str_accum = str_accum "\t"
                        else str_accum = str_accum ch
                    }
                } else if (ch == "\"") {
                    i++
                    break
                } else {
                    str_accum = str_accum ch
                }
                i++
            }
            tokens[++num_toks] = "\"" str_accum "\""
            continue
        }

        # Atoms: Symbols and Numbers
        start = i
        while (i <= len) {
            ch = substr(src, i, 1)
            if (ch ~ /[ \t\r\n();"]/ || ch == "'") break
            i++
        }
        tokens[++num_toks] = substr(src, start, i - start)
    }

    tok_count = num_toks
    tok_pos = 1
}

# ==============================================================================
# Parser
# ==============================================================================

function parse_token(    tok) {
    if (tok_pos > tok_count) return 0
    tok = tokens[tok_pos++]

    if (tok == "(") {
        return parse_list()
    } else if (tok == "'") {
        # 'exp -> (quote exp)
        return cons(new_node(TYPE_SYM, "quote"), cons(parse_token(), NODE_NIL))
    } else if (tok == ")") {
        print "Error: Unexpected ')'" > "/dev/stderr"
        return NODE_NIL
    } else {
        return parse_atom(tok)
    }
}

function parse_list(    head, tail, item) {
    head = NODE_NIL
    tail = 0

    while (tok_pos <= tok_count && tokens[tok_pos] != ")") {
        item = parse_token()
        if (head == NODE_NIL) {
            head = cons(item, NODE_NIL)
            tail = head
        } else {
            cdr_node[tail] = cons(item, NODE_NIL)
            tail = cdr_node[tail]
        }
    }

    if (tok_pos <= tok_count && tokens[tok_pos] == ")") {
        tok_pos++
    } else {
        print "Error: Missing closing ')'" > "/dev/stderr"
    }

    return head
}

function parse_atom(tok) {
    if (substr(tok, 1, 1) == "\"" && substr(tok, length(tok), 1) == "\"") {
        return new_node(TYPE_STR, substr(tok, 2, length(tok) - 2))
    }
    if (tok ~ /^[-+]?[0-9]+$/ || tok ~ /^[-+]?[0-9]+\.[0-9]+$/) {
        return new_node(TYPE_NUM, tok + 0)
    }
    return new_node(TYPE_SYM, tok)
}

# ==============================================================================
# String Formatting
# ==============================================================================

function to_string(id,    t, res, curr) {
    if (id == 0 || id == NODE_NIL) return "()"
    t = node_type[id]

    if (t == TYPE_NUM) return node_val[id]
    if (t == TYPE_SYM) return node_val[id]
    if (t == TYPE_STR) return "\"" node_val[id] "\""
    if (t == TYPE_PRIM) return "<primitive " node_val[id] ">"
    if (t == TYPE_CLOSURE) return "<procedure>"

    if (t == TYPE_PAIR) {
        res = "("
        curr = id
        while (curr != 0 && curr != NODE_NIL) {
            if (node_type[curr] != TYPE_PAIR) {
                res = res " . " to_string(curr)
                break
            }
            res = res to_string(car_node[curr])
            curr = cdr_node[curr]
            if (curr != 0 && curr != NODE_NIL) {
                res = res " "
            }
        }
        return res ")"
    }

    return "#<unknown>"
}

function is_truthy(v) {
    if (v == 0 || v == NODE_NIL) return 0
    if (node_type[v] == TYPE_SYM && node_val[v] == "#f") return 0
    return 1
}

# ==============================================================================
# Evaluator
# ==============================================================================

function eval_lisp(expression, env,    t, head, hval, sym, val, cond_clauses, c, test_node, t_val, exprs, args, proc, new_e, p_curr, a_curr, res, body_curr) {
    if (expression == 0 || expression == NODE_NIL) return expression
    t = node_type[expression]

    if (t == TYPE_NUM || t == TYPE_STR) return expression
    if (t == TYPE_SYM) {
        sym = node_val[expression]
        return env_get(env, sym)
    }

    if (t != TYPE_PAIR) return expression

    # Special forms inspection
    head = car_node[expression]
    if (node_type[head] == TYPE_SYM) {
        hval = node_val[head]

        # (quote e)
        if (hval == "quote") {
            return car_node[cdr_node[expression]]
        }

        # (if test conseq [alt])
        if (hval == "if") {
            args = cdr_node[expression]
            t_val = eval_lisp(car_node[args], env)
            if (is_truthy(t_val)) {
                return eval_lisp(car_node[cdr_node[args]], env)
            } else if (cdr_node[cdr_node[args]] != NODE_NIL) {
                return eval_lisp(car_node[cdr_node[cdr_node[args]]], env)
            }
            return NODE_NIL
        }

        # (cond (test1 exp1...) (else expN...))
        if (hval == "cond") {
            cond_clauses = cdr_node[expression]
            while (cond_clauses != NODE_NIL && cond_clauses != 0) {
                c = car_node[cond_clauses]
                test_node = car_node[c]
                if (node_type[test_node] == TYPE_SYM && node_val[test_node] == "else") {
                    exprs = cdr_node[c]
                    res = NODE_NIL
                    while (exprs != NODE_NIL && exprs != 0) {
                        res = eval_lisp(car_node[exprs], env)
                        exprs = cdr_node[exprs]
                    }
                    return res
                } else {
                    t_val = eval_lisp(test_node, env)
                    if (is_truthy(t_val)) {
                        exprs = cdr_node[c]
                        res = t_val
                        while (exprs != NODE_NIL && exprs != 0) {
                            res = eval_lisp(car_node[exprs], env)
                            exprs = cdr_node[exprs]
                        }
                        return res
                    }
                }
                cond_clauses = cdr_node[cond_clauses]
            }
            return NODE_NIL
        }

        # (define var exp) or (define (fn p1 p2...) b1 b2...)
        if (hval == "define") {
            args = cdr_node[expression]
            if (node_type[car_node[args]] == TYPE_PAIR) {
                # (define (fn . params) . body)
                proc = new_node(TYPE_CLOSURE, "")
                sym = node_val[car_node[car_node[args]]]
                closure_params[proc] = cdr_node[car_node[args]]
                closure_body[proc] = cdr_node[args]
                closure_env[proc] = env
                env_bind(env, sym, proc)
                return proc
            } else {
                sym = node_val[car_node[args]]
                val = eval_lisp(car_node[cdr_node[args]], env)
                env_bind(env, sym, val)
                return val
            }
        }

        # (set! var exp)
        if (hval == "set!") {
            args = cdr_node[expression]
            sym = node_val[car_node[args]]
            val = eval_lisp(car_node[cdr_node[args]], env)
            return env_set(env, sym, val)
        }

        # (lambda (p1 p2...) b1 b2...)
        if (hval == "lambda") {
            args = cdr_node[expression]
            proc = new_node(TYPE_CLOSURE, "")
            closure_params[proc] = car_node[args]
            closure_body[proc] = cdr_node[args]
            closure_env[proc] = env
            return proc
        }

        # (begin e1 e2 ...)
        if (hval == "begin") {
            exprs = cdr_node[expression]
            res = NODE_NIL
            while (exprs != NODE_NIL && exprs != 0) {
                res = eval_lisp(car_node[exprs], env)
                exprs = cdr_node[exprs]
            }
            return res
        }
    }

    # Application: (proc arg1 arg2 ...)
    proc = eval_lisp(car_node[expression], env)

    # Evaluate all arguments
    args = eval_args(cdr_node[expression], env)

    if (node_type[proc] == TYPE_PRIM) {
        return apply_prim(node_val[proc], args)
    } else if (node_type[proc] == TYPE_CLOSURE) {
        new_e = new_env(closure_env[proc])
        p_curr = closure_params[proc]
        a_curr = args

        while (p_curr != NODE_NIL && p_curr != 0 && a_curr != NODE_NIL && a_curr != 0) {
            env_bind(new_e, node_val[car_node[p_curr]], car_node[a_curr])
            p_curr = cdr_node[p_curr]
            a_curr = cdr_node[a_curr]
        }

        # Execute body expressions
        res = NODE_NIL
        body_curr = closure_body[proc]
        while (body_curr != NODE_NIL && body_curr != 0) {
            res = eval_lisp(car_node[body_curr], new_e)
            body_curr = cdr_node[body_curr]
        }
        return res
    }

    print "Error: Non-procedure application: " to_string(proc) > "/dev/stderr"
    return NODE_NIL
}

function eval_args(args_list, env,    head, tail, item) {
    head = NODE_NIL
    tail = 0
    while (args_list != NODE_NIL && args_list != 0) {
        item = eval_lisp(car_node[args_list], env)
        if (head == NODE_NIL) {
            head = cons(item, NODE_NIL)
            tail = head
        } else {
            cdr_node[tail] = cons(item, NODE_NIL)
            tail = cdr_node[tail]
        }
        args_list = cdr_node[args_list]
    }
    return head
}

function apply_prim(name, args,    curr, a1, a2, res, count, out_str, first) {
    if (name == "+") {
        res = 0
        curr = args
        while (curr != NODE_NIL && curr != 0) {
            res += node_val[car_node[curr]]
            curr = cdr_node[curr]
        }
        return new_node(TYPE_NUM, res)
    }

    if (name == "-") {
        if (args == NODE_NIL) return new_node(TYPE_NUM, 0)
        a1 = node_val[car_node[args]]
        if (cdr_node[args] == NODE_NIL) return new_node(TYPE_NUM, -a1)
        res = a1
        curr = cdr_node[args]
        while (curr != NODE_NIL && curr != 0) {
            res -= node_val[car_node[curr]]
            curr = cdr_node[curr]
        }
        return new_node(TYPE_NUM, res)
    }

    if (name == "*") {
        res = 1
        curr = args
        while (curr != NODE_NIL && curr != 0) {
            res *= node_val[car_node[curr]]
            curr = cdr_node[curr]
        }
        return new_node(TYPE_NUM, res)
    }

    if (name == "/") {
        a1 = node_val[car_node[args]]
        curr = cdr_node[args]
        if (curr == NODE_NIL) {
            if (a1 == 0) {
                print "Error: division by zero" > "/dev/stderr"
                return NODE_NIL
            }
            return new_node(TYPE_NUM, 1 / a1)
        }
        res = a1
        while (curr != NODE_NIL && curr != 0) {
            val = node_val[car_node[curr]]
            if (val == 0) {
                print "Error: division by zero" > "/dev/stderr"
                return NODE_NIL
            }
            res /= val
            curr = cdr_node[curr]
        }
        return new_node(TYPE_NUM, res)
    }

    if (name == "modulo") {
        a1 = node_val[car_node[args]]
        a2 = node_val[car_node[cdr_node[args]]]
        if (a2 == 0) {
            print "Error: modulo by zero" > "/dev/stderr"
            return NODE_NIL
        }
        return new_node(TYPE_NUM, a1 % a2)
    }

    if (name == "<" || name == ">" || name == "<=" || name == ">=" || name == "=") {
        a1 = node_val[car_node[args]]
        a2 = node_val[car_node[cdr_node[args]]]
        res = 0
        if (name == "<") res = (a1 < a2)
        else if (name == ">") res = (a1 > a2)
        else if (name == "<=") res = (a1 <= a2)
        else if (name == ">=") res = (a1 >= a2)
        else if (name == "=") res = (a1 == a2)
        return env_get(GLOBAL_ENV, res ? "#t" : "#f")
    }

    if (name == "not") {
        a1 = car_node[args]
        if (node_type[a1] == TYPE_SYM && node_val[a1] == "#f") {
            return env_get(GLOBAL_ENV, "#t")
        }
        return env_get(GLOBAL_ENV, "#f")
    }

    if (name == "cons") {
        a1 = car_node[args]
        a2 = car_node[cdr_node[args]]
        return cons(a1, a2)
    }

    if (name == "car") {
        a1 = car_node[args]
        if (node_type[a1] == TYPE_PAIR) return car_node[a1]
        print "Error: car requires pair" > "/dev/stderr"
        return NODE_NIL
    }

    if (name == "cdr") {
        a1 = car_node[args]
        if (node_type[a1] == TYPE_PAIR) return cdr_node[a1]
        print "Error: cdr requires pair" > "/dev/stderr"
        return NODE_NIL
    }

    if (name == "null?") {
        a1 = car_node[args]
        return env_get(GLOBAL_ENV, (a1 == NODE_NIL || a1 == 0) ? "#t" : "#f")
    }

    if (name == "pair?") {
        a1 = car_node[args]
        return env_get(GLOBAL_ENV, (node_type[a1] == TYPE_PAIR) ? "#t" : "#f")
    }

    if (name == "list") {
        return args
    }

    if (name == "length") {
        count = 0
        curr = car_node[args]
        while (curr != NODE_NIL && curr != 0 && node_type[curr] == TYPE_PAIR) {
            count++
            curr = cdr_node[curr]
        }
        return new_node(TYPE_NUM, count)
    }

    if (name == "display") {
        curr = car_node[args]
        if (node_type[curr] == TYPE_STR) {
            printf "%s", node_val[curr]
        } else {
            printf "%s", to_string(curr)
        }
        return NODE_NIL
    }

    if (name == "newline") {
        printf "\n"
        return NODE_NIL
    }

    if (name == "print") {
        curr = args
        first = 1
        while (curr != NODE_NIL && curr != 0) {
            a1 = car_node[curr]
            if (!first) printf " "
            first = 0
            if (node_type[a1] == TYPE_STR) printf "%s", node_val[a1]
            else printf "%s", to_string(a1)
            curr = cdr_node[curr]
        }
        printf "\n"
        return NODE_NIL
    }

    print "Error: Unknown primitive: " name > "/dev/stderr"
    return NODE_NIL
}

# ==============================================================================
# REPL & Execution Driver
# ==============================================================================

function count_balance(    i, b) {
    b = 0
    for (i = 1; i <= tok_count; i++) {
        if (tokens[i] == "(") b++
        else if (tokens[i] == ")") b--
    }
    return b
}

function run_repl(    line, buffer, b, expr, res, trimmed) {
    printf "===============================================\n"
    printf "   micro-lisp Interactive REPL (AWK edition)\n"
    printf "   Type (exit) or quit to exit.\n"
    printf "===============================================\n"
    fflush()

    while (1) {
        printf "micro-lisp> "
        fflush()
        if ((getline line) <= 0) break

        trimmed = line
        sub(/^[ \t\r\n]+/, "", trimmed)
        sub(/[ \t\r\n]+$/, "", trimmed)

        if (trimmed == "") continue
        if (trimmed == "exit" || trimmed == "quit" || trimmed == "(exit)" || trimmed == "(quit)") {
            print "Bye!"
            break
        }

        buffer = line
        tokenize_str(buffer)
        b = count_balance()

        while (b > 0) {
            printf "... "
            fflush()
            if ((getline line) <= 0) break
            buffer = buffer "\n" line
            tokenize_str(buffer)
            b = count_balance()
        }

        tok_pos = 1
        while (tok_pos <= tok_count) {
            expr = parse_token()
            if (expr != 0) {
                res = eval_lisp(expr, GLOBAL_ENV)
                if (res != 0 && res != NODE_NIL) {
                    print "=> " to_string(res)
                } else if (res == NODE_NIL) {
                    print "=> ()"
                }
            }
        }
        fflush()
    }
}

BEGIN {
    init_lisp()
    if (REPL == 1) {
        run_repl()
        exit 0
    }
    all_input = ""
}

{
    all_input = all_input "\n" $0
}

END {
    if (REPL == 1) exit 0
    if (length(all_input) > 0) {
        tokenize_str(all_input)
        while (tok_pos <= tok_count) {
            expr = parse_token()
            if (expr != 0) {
                res = eval_lisp(expr, GLOBAL_ENV)
            }
        }
    }
}
