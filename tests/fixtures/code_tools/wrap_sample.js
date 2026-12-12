/** Sample JavaScript file for code_wrap_node tests. */

function unprotected() {
    return riskyOperation();
}

class Service {
    handle(request) {
        return process(request);
    }
}

const safe = () => {
    return doWork();
};
